"""Run history, --status, and failure / missed-run alerts."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from syllasync.alerts import (
    consider_status_alert,
    deliver,
    discord_alert_configured,
    failure_message,
    maybe_alert,
    missed_message,
)
from syllasync.canvas_module import CanvasFetchError
from syllasync.cli import fetch_all_data, main
from syllasync.run_history import (
    PipelineRun,
    alert_log_path,
    append_run,
    config_health,
    format_status,
    history_backup_path,
    history_path,
    item_counts,
    load_runs,
    missed_run,
    status_exit_code,
)

TOKEN = "test-only-canvas-token-value"
WEBHOOK = "https://discord.com/api/webhooks/123/test-only-webhook-secret"
CALENDAR_ID = "user@school.edu"
SHEET_ID = "sheet-id-not-for-logs"
NOW = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)

FAKE_SA = {
    "type": "service_account",
    "project_id": "example-project",
    "private_key_id": "fake-key-id",
    "private_key": "-----BEGIN PRIVATE KEY-----\\nTEST-ONLY-FAKE-KEY\\n-----END PRIVATE KEY-----\\n",
    "client_email": "sa@example.iam.gserviceaccount.com",
    "client_id": "100000000000000000000",
    "token_uri": "https://oauth2.googleapis.com/token",
}


def _record(**overrides) -> dict:
    base = {
        "timestamp": NOW.isoformat(timespec="seconds"),
        "duration_seconds": 1.5,
        "status": "success",
        "added": 1,
        "updated": 2,
        "skipped": 3,
        "warnings": [],
        "errors": [],
        "failed_steps": [],
    }
    base.update(overrides)
    return base


def _patch_config(monkeypatch, tmp_path: Path, *, calendar: str = "", discord: str = "") -> None:
    creds = tmp_path / "credentials.json"
    creds.write_text(json.dumps(FAKE_SA), encoding="utf-8")
    monkeypatch.setattr("syllasync.config.CANVAS_URL", "https://school.example.edu")
    monkeypatch.setattr("syllasync.config.CANVAS_TOKEN", TOKEN)
    monkeypatch.setattr("syllasync.config.GOOGLE_SHEET_ID", SHEET_ID)
    monkeypatch.setattr("syllasync.config.GOOGLE_CALENDAR_ID", calendar)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", discord)
    monkeypatch.setattr("syllasync.config.GEMINI_API_KEY", "")
    monkeypatch.setattr("syllasync.config.LOCAL_TIMEZONE", "UTC")
    monkeypatch.setattr("syllasync.config.SCHEDULE_PATH", tmp_path / "schedule.json")
    monkeypatch.setattr("syllasync.config.CREDENTIALS_PATH", creds)
    monkeypatch.setattr("syllasync.config.TOKEN_PATH", tmp_path / "token.json")
    monkeypatch.setattr("syllasync.config.SYNC_CALENDAR", True)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", True)
    monkeypatch.setenv("CANVAS_TOKEN", TOKEN)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", discord or WEBHOOK)
    monkeypatch.setenv("GOOGLE_SHEET_ID", SHEET_ID)


def _ready_for_sync(monkeypatch) -> None:
    monkeypatch.setattr("syllasync.cli.canvas_ready", lambda: True)
    monkeypatch.setattr("syllasync.cli.google_sheets_ready", lambda: True)
    monkeypatch.setattr(
        "syllasync.cli.fetch_all_data",
        lambda **_kwargs: ([], [], False),
    )


def _history_text() -> str:
    parts = []
    for path in (history_path(), history_backup_path()):
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_item_counts_added_updated_and_skipped():
    counts = item_counts(
        {"a": "2026-01-01", "b": "2026-01-02"},
        {"a": "2026-01-03", "c": "2026-01-04"},
        discarded=5,
    )
    assert counts == {"added": 1, "updated": 1, "skipped": 5}


def test_history_round_trip_and_redacts_secrets(monkeypatch):
    monkeypatch.setenv("CANVAS_TOKEN", TOKEN)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", WEBHOOK)
    private = "-----BEGIN PRIVATE KEY-----\nSECRETKEYDATA\n-----END PRIVATE KEY-----"
    stored = append_run(
        _record(
            status="failed",
            warnings=[f"warn {TOKEN}"],
            errors=[
                f"bearer {TOKEN} at {WEBHOOK} {private} Authorization: Bearer abcdefghijklmnop"
            ],
            failed_steps=["Canvas"],
        )
    )
    assert stored["added"] == 1
    assert stored["updated"] == 2
    assert stored["skipped"] == 3
    assert stored["status"] == "failed"
    assert stored["failed_steps"] == ["Canvas"]
    raw = _history_text()
    assert TOKEN not in raw
    assert "test-only-webhook-secret" not in raw
    assert "SECRETKEYDATA" not in raw
    assert "abcdefghijklmnop" not in raw
    assert "<redacted>" in raw
    assert "\n{" not in raw
    loaded = load_runs()
    assert len(loaded) == 1
    assert loaded[0]["errors"]
    assert TOKEN not in loaded[0]["errors"][0]


def test_history_rotates_and_keeps_the_newest_record(monkeypatch):
    monkeypatch.setattr("syllasync.run_history.MAX_LOG_BYTES", 220)
    first = append_run(_record(timestamp="2026-11-27T18:00:00+00:00", errors=["first-run-marker"]))
    append_run(_record(timestamp="2026-11-28T18:00:00+00:00", errors=["second-run-marker"]))
    append_run(_record(timestamp="2026-11-29T18:00:00+00:00", errors=["third-run-marker"]))
    assert history_backup_path().is_file()
    assert history_path().stat().st_size <= 220 or history_path().stat().st_size < 2000
    stamps = [item["timestamp"] for item in load_runs()]
    assert stamps[-1] == "2026-11-29T18:00:00+00:00"
    assert "2026-11-27T18:00:00+00:00" not in stamps
    assert first["errors"] == ["first-run-marker"]
    raw = _history_text()
    assert "third-run-marker" in raw
    assert "first-run-marker" not in raw


def test_missed_run_uses_last_success_and_a_26_hour_threshold():
    assert missed_run(None, NOW) is False
    assert missed_run(NOW - timedelta(hours=26), NOW) is False
    assert missed_run(NOW - timedelta(hours=26, seconds=1), NOW) is True
    assert missed_run(NOW + timedelta(minutes=1), NOW) is False


def test_status_exit_code_follows_the_last_run():
    assert status_exit_code([]) == 0
    assert status_exit_code([_record(status="success")]) == 0
    assert status_exit_code([_record(status="success"), _record(status="failed")]) == 1


def test_status_report_lists_runs_and_hides_secret_values(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID, discord=WEBHOOK)
    monkeypatch.setattr("syllasync.config.SYNC_CALENDAR", False)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    append_run(_record(status="failed", errors=[f"boom {TOKEN}"], failed_steps=["Sheet"]))
    health = config_health()
    text = format_status(load_runs(), health, now=NOW)
    assert "Last success: none" in text
    assert "Last run: failed" in text
    assert "added=1 updated=2 skipped=3" in text
    assert "steps=Sheet" in text
    assert "Canvas: reachable" in text
    assert "Sheet: reachable" in text
    assert "Calendar: disabled (SYNC_CALENDAR=0)" in text
    assert "Discord: disabled (SYNC_DISCORD=0)" in text
    assert TOKEN not in text
    assert SHEET_ID not in text
    assert CALENDAR_ID not in text
    assert "test-only-webhook-secret" not in text

    monkeypatch.setattr("syllasync.config.SYNC_CALENDAR", True)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", True)
    enabled = dict(config_health())
    assert enabled["Calendar"] == "enabled"
    assert enabled["Discord"] == "enabled"


def test_status_command_exit_code(monkeypatch, capsys):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", "")
    append_run(_record(status="success", timestamp="2026-11-29T17:00:00+00:00"))
    monkeypatch.setattr(sys, "argv", ["main.py", "--status"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert "Last run: success" in capsys.readouterr().out

    append_run(_record(status="failed", timestamp="2026-11-29T18:00:00+00:00", failed_steps=["Canvas"]))
    monkeypatch.setattr(sys, "argv", ["main.py", "--status"])
    with pytest.raises(SystemExit) as captured:
        main()
    assert captured.value.code == 1
    output = capsys.readouterr().out
    assert "Last run: failed" in output
    assert "steps=Canvas" in output


def test_failure_message_names_the_step_and_the_fix():
    text = failure_message(
        {"failed_steps": ["Canvas", "Sheet"], "errors": [f"down {TOKEN}"]},
    )
    assert "Step: Canvas, Sheet" in text
    assert "CANVAS_URL" in text
    assert "GOOGLE_SHEET_ID" in text
    assert "Fix:" in text
    parse_text = failure_message({"failed_steps": ["parse"], "errors": ["bad pdf"]})
    assert "Step: parse" in parse_text
    calendar_text = failure_message({"failed_steps": ["Calendar"], "errors": ["no calendar"]})
    assert "SYNC_CALENDAR=0" in calendar_text


def test_alert_streak_sends_one_discord_message(monkeypatch):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", True)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", WEBHOOK)
    posted: list[str] = []

    def fake_post(message: str) -> None:
        posted.append(message)

    monkeypatch.setattr("syllasync.alerts.post_discord", fake_post)
    assert discord_alert_configured() is True
    assert maybe_alert("failed", failure_message({"failed_steps": ["Canvas"], "errors": ["nope"]})) is True
    assert maybe_alert("failed", failure_message({"failed_steps": ["Sheet"], "errors": ["again"]})) is False
    assert len(posted) == 1
    assert "Step: Canvas" in posted[0]
    assert not alert_log_path().exists()


def test_alert_uses_local_fallback_when_discord_is_off(monkeypatch):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", WEBHOOK)
    notes: list[str] = []
    monkeypatch.setattr(
        "syllasync.alerts.desktop_notify",
        lambda title, message: notes.append(message) or True,
    )

    def fail_post(_message: str) -> None:
        raise AssertionError("Discord must not be called when SYNC_DISCORD is off")

    monkeypatch.setattr("syllasync.alerts.post_discord", fail_post)
    assert deliver(failure_message({"failed_steps": ["Calendar"], "errors": [f"x {WEBHOOK}"]})) == "local"
    logged = alert_log_path().read_text(encoding="utf-8")
    assert "Step: Calendar" in logged
    assert "test-only-webhook-secret" not in logged
    assert notes and "test-only-webhook-secret" not in notes[0]


def test_discord_failure_falls_back_to_the_local_log(monkeypatch):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", True)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", WEBHOOK)

    def fail_post(_message: str) -> None:
        raise ValueError(f"HTTP 404 for {WEBHOOK}")

    monkeypatch.setattr("syllasync.alerts.post_discord", fail_post)
    assert maybe_alert("failed", "SyllaSync run failed.\nStep: Sheet\nError: denied\nFix: check the sheet.")
    assert "Step: Sheet" in alert_log_path().read_text(encoding="utf-8")
    assert "test-only-webhook-secret" not in alert_log_path().read_text(encoding="utf-8")
    assert maybe_alert("failed", "second") is False


def test_missed_run_alerts_once_until_success(monkeypatch):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", "")
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")
    append_run(_record(timestamp=(NOW - timedelta(hours=26)).isoformat(timespec="seconds")))
    assert consider_status_alert(load_runs(), NOW) is False
    assert sent == []

    append_run(
        _record(
            timestamp=(NOW - timedelta(hours=30)).isoformat(timespec="seconds"),
            status="success",
        )
    )
    # The newest run is still the 30h-old success only if it sorts last.
    # Append order is file order, so the 30h record is last and is a success.
    assert load_runs()[-1]["status"] == "success"
    assert consider_status_alert(load_runs(), NOW) is True
    assert consider_status_alert(load_runs(), NOW) is False
    assert len(sent) == 1
    assert "missed" in sent[0].lower()
    assert "26" in sent[0]
    assert "python main.py --all" in sent[0]

    fresh = PipelineRun(dry_run=False)
    fresh.finished = True
    fresh.close()
    assert fresh.status == "success"
    failed = PipelineRun(dry_run=False)
    failed.fail("parse", "could not read the pdf")
    failed.close()
    assert len(sent) == 2
    assert "Step: parse" in sent[-1]


def test_missed_message_does_not_include_a_token(monkeypatch):
    monkeypatch.setenv("CANVAS_TOKEN", TOKEN)
    text = missed_message(NOW - timedelta(hours=30), NOW)
    assert "missed" in text.lower()
    assert TOKEN not in text


def test_parse_failure_is_recorded_and_alerted(monkeypatch):
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", "")
    monkeypatch.setattr("syllasync.cli.STALE_YEAR_WARNINGS", [])
    monkeypatch.setattr("syllasync.cli.fetch_canvas_assignments", lambda: [{"Course": "COURSE 101"}])
    monkeypatch.setattr("syllasync.cli.fetch_canvas_announcement_exams", lambda: [])

    def broken():
        raise RuntimeError(f"syllabus parse failed {TOKEN}")

    monkeypatch.setattr("syllasync.cli.fetch_syllabus_assignments", broken)
    monkeypatch.setenv("CANVAS_TOKEN", TOKEN)
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")
    session = PipelineRun(dry_run=False)
    fetch_all_data(allow_partial=True, syllabus_only=False, tracker=session)
    assert session.failed_steps == ["parse"]
    session.close()
    assert load_runs()[-1]["status"] == "failed"
    assert "parse" in load_runs()[-1]["failed_steps"]
    assert TOKEN not in _history_text()
    assert sent and "Step: parse" in sent[0]
    assert TOKEN not in sent[0]


def test_sheet_only_success_logs_counts_and_does_not_alert(monkeypatch, tmp_path, capsys):
    _patch_config(monkeypatch, tmp_path)
    _ready_for_sync(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--skip-canvas-download"])
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")

    def export(*_args, **_kwargs):
        frame = pd.DataFrame({"Course": ["COURSE 101"], "Task_ID": ["canvas_1"]})
        frame.attrs["syllasync_counts"] = {"added": 2, "updated": 1, "skipped": 4}
        return frame

    monkeypatch.setattr("syllasync.cli.export_to_google_sheet", export)
    main()
    captured = capsys.readouterr()
    assert "SUCCESS" in captured.out
    assert TOKEN not in captured.out + captured.err
    assert "test-only-webhook-secret" not in captured.out + captured.err
    runs = load_runs()
    assert len(runs) == 1
    assert runs[0]["status"] == "success"
    assert runs[0]["added"] == 2
    assert runs[0]["updated"] == 1
    assert runs[0]["skipped"] == 4
    assert sent == []


def test_dry_run_is_not_recorded(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path)
    _ready_for_sync(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--dry-run", "--skip-canvas-download"])
    monkeypatch.setattr(
        "syllasync.cli.export_to_google_sheet",
        lambda *_args, **_kwargs: pd.DataFrame({"Course": ["COURSE 101"]}),
    )
    monkeypatch.setattr("syllasync.google_calendar_module.push_to_google_calendar", lambda *_a, **_k: {})
    monkeypatch.setattr("syllasync.cli.send_weekly_digest", lambda *_a, **_k: None)
    main()
    assert load_runs() == []


def test_canvas_failure_alerts_once_per_streak(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path)
    monkeypatch.setattr("syllasync.cli.canvas_ready", lambda: True)
    monkeypatch.setattr("syllasync.cli.google_sheets_ready", lambda: True)
    monkeypatch.setenv("CANVAS_TOKEN", TOKEN)
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")

    def boom(**_kwargs):
        raise CanvasFetchError(f"Canvas rejected {TOKEN}")

    monkeypatch.setattr("syllasync.cli.fetch_all_data", boom)
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--skip-canvas-download"])
    with pytest.raises(SystemExit) as first:
        main()
    assert first.value.code == 1
    with pytest.raises(SystemExit) as second:
        main()
    assert second.value.code == 1
    assert len(sent) == 1
    assert "Step: Canvas" in sent[0]
    assert "Fix:" in sent[0]
    assert TOKEN not in sent[0]
    assert TOKEN not in _history_text()
    assert [item["status"] for item in load_runs()] == ["failed", "failed"]
    assert load_runs()[-1]["failed_steps"] == ["Canvas"]


def test_sheet_and_calendar_failures_name_the_step(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID, discord=WEBHOOK)
    _ready_for_sync(monkeypatch)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")
    monkeypatch.setattr(sys, "argv", ["main.py", "--google", "--skip-canvas-download"])

    def broken_sheet(*_args, **_kwargs):
        raise RuntimeError(f"sheet write failed {SHEET_ID}")

    monkeypatch.setattr("syllasync.cli.export_to_google_sheet", broken_sheet)
    with pytest.raises(SystemExit) as sheet_exit:
        main()
    assert sheet_exit.value.code == 1
    assert "Step: Sheet" in sent[-1]
    assert SHEET_ID not in sent[-1]
    assert SHEET_ID not in _history_text()

    from syllasync.alerts import clear_alert_streak

    clear_alert_streak()
    monkeypatch.setattr(
        "syllasync.cli.export_to_google_sheet",
        lambda *_args, **_kwargs: pd.DataFrame({"Course": ["COURSE 101"]}),
    )

    def broken_calendar(*_args, **_kwargs):
        raise RuntimeError("calendar sync failed")

    monkeypatch.setattr("syllasync.google_calendar_module.push_to_google_calendar", broken_calendar)
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--skip-canvas-download"])
    with pytest.raises(SystemExit) as calendar_exit:
        main()
    assert calendar_exit.value.code == 1
    assert "Step: Calendar" in sent[-1]
    assert CALENDAR_ID not in sent[-1]
    assert "test-only-webhook-secret" not in sent[-1]


def test_late_success_sends_one_missed_alert(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path)
    _ready_for_sync(monkeypatch)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", False)
    append_run(_record(timestamp=(NOW - timedelta(hours=40)).isoformat(timespec="seconds")))
    sent: list[str] = []
    monkeypatch.setattr("syllasync.alerts.deliver", lambda message: sent.append(message) or "local")

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    monkeypatch.setattr("syllasync.run_history.datetime", Frozen)
    monkeypatch.setattr(
        "syllasync.cli.export_to_google_sheet",
        lambda *_args, **_kwargs: pd.DataFrame({"Course": ["COURSE 101"]}),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--skip-canvas-download"])
    main()
    assert len(sent) == 1
    assert "missed" in sent[0].lower()
    assert load_runs()[-1]["status"] == "success"
    assert status_exit_code(load_runs()) == 0
