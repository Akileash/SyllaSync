"""Calendar and Discord are optional. Sheet-only runs must not fail closed."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from syllasync.cli import (
    apply_all_flag,
    calendar_skip_message,
    discord_skip_message,
    env_requirements,
    main,
    parse_args,
)
from syllasync.config import collect_config_issues, format_config_report, validate_env

TOKEN = "test-only-canvas-token"
WEBHOOK = "https://discord.com/api/webhooks/123/test-only-webhook-secret"
CALENDAR_ID = "user@school.edu"
SHEET_ID = "sheet-id-123"
ICAL_URL = "https://calendar.google.com/calendar/ical/secret-calendar/basic.ics"

FAKE_SA = {
    "type": "service_account",
    "project_id": "example-project",
    "private_key_id": "fake-key-id",
    "private_key": "-----BEGIN PRIVATE KEY-----\\nTEST-ONLY-FAKE-KEY\\n-----END PRIVATE KEY-----\\n",
    "client_email": "sa@example.iam.gserviceaccount.com",
    "client_id": "100000000000000000000",
    "token_uri": "https://oauth2.googleapis.com/token",
}


def _args(**overrides) -> argparse.Namespace:
    values = {
        "google": True,
        "calendar": True,
        "weekly": True,
        "syllabus_only": False,
        "all": True,
        "dry_run": False,
        "check": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def _patch_config(
    monkeypatch,
    tmp_path: Path,
    *,
    calendar: str = "",
    discord: str = "",
    sync_calendar: bool = True,
    sync_discord: bool = True,
    sheet: str = SHEET_ID,
) -> None:
    creds = tmp_path / "credentials.json"
    creds.write_text(json.dumps(FAKE_SA), encoding="utf-8")
    monkeypatch.setattr("syllasync.config.CANVAS_URL", "https://school.example.edu")
    monkeypatch.setattr("syllasync.config.CANVAS_TOKEN", TOKEN)
    monkeypatch.setattr("syllasync.config.GOOGLE_SHEET_ID", sheet)
    monkeypatch.setattr("syllasync.config.GOOGLE_CALENDAR_ID", calendar)
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", discord)
    monkeypatch.setattr("syllasync.config.GEMINI_API_KEY", "")
    monkeypatch.setattr("syllasync.config.LOCAL_TIMEZONE", "UTC")
    monkeypatch.setattr("syllasync.config.SCHEDULE_PATH", tmp_path / "schedule.json")
    monkeypatch.setattr("syllasync.config.CREDENTIALS_PATH", creds)
    monkeypatch.setattr("syllasync.config.TOKEN_PATH", tmp_path / "token.json")
    monkeypatch.setattr("syllasync.config.SYNC_CALENDAR", sync_calendar)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", sync_discord)


def _errors(issues) -> list:
    return [issue for issue in issues if issue.level == "error"]


def _report_for(args) -> tuple[str, list]:
    issues = collect_config_issues(**env_requirements(args))
    return format_config_report(issues), _errors(issues)


def test_env_example_marks_required_and_optional_settings():
    text = Path("examples/.env.example").read_text(encoding="utf-8")
    assert "Required" in text
    assert "CANVAS_URL" in text
    assert "CANVAS_TOKEN" in text
    assert "GOOGLE_SHEET_ID" in text
    assert "Optional" in text
    assert "GOOGLE_CALENDAR_ID" in text
    assert "DISCORD_WEBHOOK_URL" in text
    assert "SYNC_CALENDAR=0" in text
    assert "SYNC_DISCORD=0" in text
    for line in text.splitlines():
        stripped = line.strip()
        assert not stripped.startswith("DISCORD_WEBHOOK_URL=")
        assert not stripped.startswith("GOOGLE_CALENDAR_ID=")


def test_all_still_requests_calendar_and_discord(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "--all"])
    args = apply_all_flag(parse_args())
    assert args.google is True
    assert args.calendar is True
    assert args.weekly is True


def test_sheet_only_check_is_warnings_not_errors(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path)
    report, errors = _report_for(_args())
    assert errors == []
    assert "GOOGLE_CALENDAR_ID" in report
    assert "DISCORD_WEBHOOK_URL" in report
    assert "skipped" in report.lower()
    assert TOKEN not in report
    assert "[ERROR]" not in report


def test_sheet_and_calendar_check_skips_discord_only(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID)
    report, errors = _report_for(_args())
    assert errors == []
    assert "DISCORD_WEBHOOK_URL" in report
    assert "SYNC_CALENDAR=0" not in report
    assert CALENDAR_ID not in report
    assert TOKEN not in report
    names = {issue.name for issue in collect_config_issues(**env_requirements(_args()))}
    assert "GOOGLE_CALENDAR_ID" not in names


def test_full_pipeline_check_has_no_integration_errors(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID, discord=WEBHOOK)
    report, errors = _report_for(_args())
    assert errors == []
    assert TOKEN not in report
    assert "test-only-webhook-secret" not in report
    assert CALENDAR_ID not in report
    assert "TEST-ONLY-FAKE-KEY" not in report


def test_sync_flags_off_skip_even_when_values_are_set(monkeypatch, tmp_path):
    _patch_config(
        monkeypatch,
        tmp_path,
        calendar=CALENDAR_ID,
        discord=WEBHOOK,
        sync_calendar=False,
        sync_discord=False,
    )
    reqs = env_requirements(_args())
    assert reqs["require_calendar"] is False
    assert reqs["require_discord"] is False
    report, errors = _report_for(_args())
    assert errors == []
    assert "SYNC_CALENDAR=0" in report
    assert "SYNC_DISCORD=0" in report
    assert CALENDAR_ID not in report
    assert "test-only-webhook-secret" not in report
    assert calendar_skip_message() == "Google Calendar skipped: SYNC_CALENDAR=0."
    assert "webhook was not logged" in (discord_skip_message() or "").lower()


def test_present_but_invalid_calendar_is_still_an_error(monkeypatch, tmp_path, capsys):
    _patch_config(monkeypatch, tmp_path, calendar=ICAL_URL, discord=WEBHOOK)
    reqs = env_requirements(_args())
    assert reqs["require_calendar"] is True
    with pytest.raises(SystemExit) as exc:
        validate_env(strict=True, **reqs)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert ICAL_URL not in combined
    assert "test-only-webhook-secret" not in combined
    assert TOKEN not in combined


def test_live_validate_accepts_sheet_only(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path)
    issues = validate_env(strict=True, **env_requirements(_args()))
    assert _errors(issues) == []


def test_missing_calendar_skip_message_names_the_setting(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar="", discord="")
    assert "GOOGLE_CALENDAR_ID" in (calendar_skip_message() or "")
    assert "DISCORD_WEBHOOK_URL" in (discord_skip_message() or "")
    assert "not logged" in (discord_skip_message() or "").lower()


def test_configured_calendar_and_discord_have_no_skip_message(monkeypatch, tmp_path):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID, discord=WEBHOOK)
    assert calendar_skip_message() is None
    assert discord_skip_message() is None


def _run_all(monkeypatch, *, calls: dict) -> str:
    monkeypatch.setattr(sys, "argv", ["main.py", "--all", "--skip-canvas-download"])
    monkeypatch.setattr("syllasync.cli.canvas_ready", lambda: True)
    monkeypatch.setattr("syllasync.cli.google_sheets_ready", lambda: True)
    monkeypatch.setattr(
        "syllasync.cli.fetch_all_data",
        lambda **_kwargs: ([], [], False),
    )

    def export(*_args, **_kwargs):
        calls["sheet"] += 1
        return pd.DataFrame({"Course": ["COURSE 101"]})

    def push(*_args, **_kwargs):
        calls["calendar"] += 1
        return {"created": 1, "updated": 0, "unchanged": 0, "deleted": 0}

    def digest(*_args, **_kwargs):
        calls["discord"] += 1

    monkeypatch.setattr("syllasync.cli.export_to_google_sheet", export)
    monkeypatch.setattr("syllasync.google_calendar_module.push_to_google_calendar", push)
    monkeypatch.setattr("syllasync.cli.send_weekly_digest", digest)
    main()
    return ""


def test_live_all_sheet_only_skips_calendar_and_discord(monkeypatch, tmp_path, capsys):
    _patch_config(monkeypatch, tmp_path)
    calls = {"sheet": 0, "calendar": 0, "discord": 0}
    _run_all(monkeypatch, calls=calls)
    combined = capsys.readouterr().out + capsys.readouterr().err
    assert calls == {"sheet": 1, "calendar": 0, "discord": 0}
    assert "Google Calendar skipped: GOOGLE_CALENDAR_ID is missing or still a placeholder." in combined
    assert "Discord skipped: DISCORD_WEBHOOK_URL is missing or still a placeholder." in combined
    assert "SUCCESS" in combined
    assert TOKEN not in combined
    assert "Traceback" not in combined


def test_live_all_sheet_and_calendar_skips_discord(monkeypatch, tmp_path, capsys):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID)
    calls = {"sheet": 0, "calendar": 0, "discord": 0}
    _run_all(monkeypatch, calls=calls)
    combined = capsys.readouterr().out + capsys.readouterr().err
    assert calls == {"sheet": 1, "calendar": 1, "discord": 0}
    assert "Discord skipped:" in combined
    assert CALENDAR_ID not in combined
    assert TOKEN not in combined
    assert "SUCCESS" in combined


def test_live_all_runs_calendar_and_discord_when_configured(monkeypatch, tmp_path, capsys):
    _patch_config(monkeypatch, tmp_path, calendar=CALENDAR_ID, discord=WEBHOOK)
    calls = {"sheet": 0, "calendar": 0, "discord": 0}
    _run_all(monkeypatch, calls=calls)
    combined = capsys.readouterr().out + capsys.readouterr().err
    assert calls == {"sheet": 1, "calendar": 1, "discord": 1}
    assert "Calendar skipped:" not in combined
    assert "Discord skipped:" not in combined
    assert "Discord digest sent." in combined
    assert "test-only-webhook-secret" not in combined
    assert TOKEN not in combined
    assert "SUCCESS" in combined


def test_sync_calendar_off_skips_a_configured_calendar(monkeypatch, tmp_path, capsys):
    _patch_config(
        monkeypatch,
        tmp_path,
        calendar=CALENDAR_ID,
        discord=WEBHOOK,
        sync_calendar=False,
    )
    calls = {"sheet": 0, "calendar": 0, "discord": 0}
    _run_all(monkeypatch, calls=calls)
    combined = capsys.readouterr().out + capsys.readouterr().err
    assert calls["sheet"] == 1
    assert calls["calendar"] == 0
    assert calls["discord"] == 1
    assert "Google Calendar skipped: SYNC_CALENDAR=0." in combined
    assert CALENDAR_ID not in combined
    assert "test-only-webhook-secret" not in combined
