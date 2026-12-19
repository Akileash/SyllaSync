"""--reset asks before deleting local files and never touches cloud data."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from syllasync.config import collect_config_issues, format_config_report
from syllasync.local_reset import (
    GENERATED_PROMPT,
    SECRET_NAMES,
    SECRET_PROMPT,
    run_reset,
)

SECRET = "test-only-reset-secret-value"
OUTSIDE = "outside-file-must-stay"


def _sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".env").write_text(f"CANVAS_TOKEN={SECRET}\n", encoding="utf-8")
    (repo / "local.env").write_text("GOOGLE_SHEET_ID=sheet-from-local-env\n", encoding="utf-8")
    (repo / "credentials.json").write_text(
        json.dumps({"private_key": SECRET, "client_email": "sa@example.iam.gserviceaccount.com"}),
        encoding="utf-8",
    )
    (repo / "token.json").write_text(json.dumps({"token": SECRET}), encoding="utf-8")
    (repo / "token.pickle").write_bytes(b"pickle-bytes")
    (repo / "syllasync_daily.cmd").write_text("@echo off\n", encoding="utf-8")
    (repo / "assignments.xlsx").write_bytes(b"PK-fake-xlsx")
    (repo / "Sylla_Sync_Dashboard.xlsx").write_bytes(b"PK-fake-dashboard")
    (repo / ".syllasync_task_state.json").write_text("{}\n", encoding="utf-8")
    logs = repo / "logs"
    logs.mkdir()
    (logs / "daily_sync.log").write_text(f"log line {SECRET}\n", encoding="utf-8")
    (repo / "schedule.json").write_text('{"term": "keep"}\n', encoding="utf-8")
    (repo / "due_overrides.json").write_text("{}\n", encoding="utf-8")
    (repo / "ignored_items.json").write_text("{}\n", encoding="utf-8")
    syllabi = repo / "syllabi"
    syllabi.mkdir()
    (syllabi / "notes.pdf").write_bytes(b"%PDF-1.4")
    return repo


def _user_data_intact(repo: Path) -> None:
    assert (repo / "schedule.json").read_text(encoding="utf-8") == '{"term": "keep"}\n'
    assert (repo / "due_overrides.json").is_file()
    assert (repo / "ignored_items.json").is_file()
    assert (repo / "syllabi" / "notes.pdf").is_file()


def test_reset_cancel_deletes_nothing(tmp_path):
    repo = _sample_repo(tmp_path)
    prompts: list[str] = []

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return "n"

    def uninstall(_task_name: str) -> int:
        raise AssertionError("schedule must not be removed without confirmation")

    code = run_reset(repo, input_fn=ask, print_fn=lambda _message: None, uninstall_fn=uninstall)
    assert code == 1
    assert prompts == [GENERATED_PROMPT]
    assert (repo / "token.json").is_file()
    assert (repo / ".env").is_file()
    assert (repo / "credentials.json").is_file()
    assert (repo / "logs" / "daily_sync.log").is_file()
    _user_data_intact(repo)


@pytest.mark.parametrize("answer", ["", "n", "no", "N", "NO", "maybe"])
def test_blank_or_no_does_not_confirm(tmp_path, answer):
    repo = _sample_repo(tmp_path)
    code = run_reset(
        repo,
        input_fn=lambda _prompt: answer,
        print_fn=lambda _message: None,
        uninstall_fn=lambda _name: (_ for _ in ()).throw(AssertionError("no")),
    )
    assert code == 1
    assert (repo / ".env").read_text(encoding="utf-8") == f"CANVAS_TOKEN={SECRET}\n"
    assert (repo / "token.json").is_file()


def test_yes_then_no_removes_generated_files_and_keeps_secrets(tmp_path):
    repo = _sample_repo(tmp_path)
    outside = tmp_path / "outside-notes.txt"
    outside.write_text(OUTSIDE, encoding="utf-8")
    seen: list[str] = []
    printed: list[str] = []
    answers = iter(["y", "no"])

    def uninstall(task_name: str) -> int:
        assert (repo / "token.json").is_file()
        assert (repo / ".env").is_file()
        seen.append(task_name)
        return 0

    code = run_reset(
        repo,
        task_name="Custom Daily",
        input_fn=lambda _prompt: next(answers),
        print_fn=printed.append,
        uninstall_fn=uninstall,
    )
    assert code == 0
    assert seen == ["Custom Daily"]
    for name in (
        "token.json",
        "token.pickle",
        "syllasync_daily.cmd",
        "assignments.xlsx",
        "Sylla_Sync_Dashboard.xlsx",
        ".syllasync_task_state.json",
    ):
        assert not (repo / name).exists()
    assert not (repo / "logs").exists()
    assert (repo / ".env").read_text(encoding="utf-8") == f"CANVAS_TOKEN={SECRET}\n"
    assert (repo / "local.env").is_file()
    assert (repo / "credentials.json").is_file()
    assert outside.read_text(encoding="utf-8") == OUTSIDE
    _user_data_intact(repo)
    joined = "\n".join(printed)
    assert SECRET not in joined
    assert "Kept .env, local.env, and credentials.json." in joined
    assert "Google Sheet" in joined
    assert "schedule" in joined.lower()


def test_explicit_yes_removes_secret_files_too(tmp_path):
    repo = _sample_repo(tmp_path)
    printed: list[str] = []
    answers = iter(["yes", "YES"])
    code = run_reset(
        repo,
        input_fn=lambda _prompt: next(answers),
        print_fn=printed.append,
        uninstall_fn=lambda _name: 0,
    )
    assert code == 0
    for name in SECRET_NAMES:
        assert not (repo / name).exists()
    assert not (repo / "token.json").exists()
    assert not (repo / "logs").exists()
    _user_data_intact(repo)
    joined = "\n".join(printed)
    assert SECRET not in joined
    assert "sheet-from-local-env" not in joined
    assert ".env" in joined
    assert "credentials.json" in joined
    assert "Reset finished." in joined
    assert "were not changed" in joined


def test_second_prompt_is_the_secret_files(tmp_path):
    repo = _sample_repo(tmp_path)
    prompts: list[str] = []
    answers = iter(["y", "n"])

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return next(answers)

    run_reset(repo, input_fn=ask, print_fn=lambda _message: None, uninstall_fn=lambda _name: 0)
    assert prompts == [GENERATED_PROMPT, SECRET_PROMPT]


def test_symlink_logs_do_not_delete_an_outside_target(tmp_path):
    repo = _sample_repo(tmp_path)
    outside = tmp_path / "outside-logs"
    outside.mkdir()
    kept = outside / "keep.txt"
    kept.write_text(OUTSIDE, encoding="utf-8")
    logs = repo / "logs"
    for child in logs.iterdir():
        child.unlink()
    logs.rmdir()
    try:
        logs.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        # Windows raises WinError 1314 when the process cannot create symlinks.
        if getattr(exc, "winerror", None) == 1314 or sys.platform == "win32":
            pytest.skip("directory symlinks need a privilege this account does not have")
        raise
    code = run_reset(
        repo,
        input_fn=lambda _prompt: "y" if "Also delete" not in _prompt else "n",
        print_fn=lambda _message: None,
        uninstall_fn=lambda _name: 0,
    )
    assert code == 0
    assert kept.read_text(encoding="utf-8") == OUTSIDE
    assert outside.is_dir()


def test_reset_on_non_windows_does_not_invoke_schtasks(monkeypatch, tmp_path):
    if sys.platform == "win32":
        pytest.skip("Windows removes the Task Scheduler job")
    repo = _sample_repo(tmp_path)

    def deny_schtasks(argv, *_args, **_kwargs):
        command = argv[0] if argv else ""
        if command == "schtasks":
            raise AssertionError("schtasks should not run")
        result = type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        return result

    monkeypatch.setattr("syllasync.schedule_installer.subprocess.run", deny_schtasks)
    code = run_reset(
        repo,
        input_fn=lambda prompt: "y" if "Also delete" not in prompt else "n",
        print_fn=lambda _message: None,
    )
    assert code == 0
    assert not (repo / "token.json").exists()
    assert (repo / ".env").is_file()


def test_reset_does_not_call_sheet_calendar_or_discord(monkeypatch, tmp_path):
    repo = _sample_repo(tmp_path)
    called: list[str] = []
    monkeypatch.setattr(
        "syllasync.google_sheets_module.push_from_records",
        lambda *_args, **_kwargs: called.append("sheets"),
    )
    monkeypatch.setattr(
        "syllasync.google_calendar_module.push_to_google_calendar",
        lambda *_args, **_kwargs: called.append("calendar"),
    )
    monkeypatch.setattr(
        "syllasync.discord_module.send_weekly_digest",
        lambda *_args, **_kwargs: called.append("discord"),
    )
    monkeypatch.setattr(
        "syllasync.schedule_installer.subprocess.run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("schtasks")),
    )
    code = run_reset(
        repo,
        input_fn=lambda _prompt: "yes",
        print_fn=lambda _message: None,
        uninstall_fn=lambda _name: 0,
    )
    assert code == 0
    assert called == []
    assert not (repo / ".env").exists()


def test_full_reset_leaves_the_same_missing_config_as_a_fresh_clone(monkeypatch, tmp_path):
    repo = _sample_repo(tmp_path)
    code = run_reset(
        repo,
        input_fn=lambda _prompt: "yes",
        print_fn=lambda _message: None,
        uninstall_fn=lambda _name: 0,
    )
    assert code == 0
    assert not (repo / ".env").exists()
    assert not (repo / "local.env").exists()
    assert not (repo / "credentials.json").exists()
    assert not (repo / "token.json").exists()

    monkeypatch.setattr("syllasync.config.CANVAS_URL", "")
    monkeypatch.setattr("syllasync.config.CANVAS_TOKEN", "")
    monkeypatch.setattr("syllasync.config.GOOGLE_SHEET_ID", "")
    monkeypatch.setattr("syllasync.config.GOOGLE_CALENDAR_ID", "")
    monkeypatch.setattr("syllasync.config.DISCORD_WEBHOOK_URL", "")
    monkeypatch.setattr("syllasync.config.GEMINI_API_KEY", "")
    monkeypatch.setattr("syllasync.config.LOCAL_TIMEZONE", "UTC")
    monkeypatch.setattr("syllasync.config.SCHEDULE_PATH", repo / "missing-schedule.json")
    monkeypatch.setattr("syllasync.config.CREDENTIALS_PATH", repo / "credentials.json")
    monkeypatch.setattr("syllasync.config.SYNC_CALENDAR", True)
    monkeypatch.setattr("syllasync.config.SYNC_DISCORD", True)
    issues = collect_config_issues(require_canvas=True)
    error_names = [issue.name for issue in issues if issue.level == "error"]
    assert "CANVAS_URL" in error_names
    assert "CANVAS_TOKEN" in error_names
    report = format_config_report(issues)
    assert SECRET not in report
    assert "sheet-from-local-env" not in report
    assert "private_key" not in report


def test_cli_reset_cancel_leaves_the_repo_untouched(monkeypatch, capsys):
    repo = Path(__file__).resolve().parents[1]
    before = sorted(path.name for path in repo.iterdir())
    monkeypatch.setattr(sys, "argv", ["main.py", "--reset"])
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    from syllasync.cli import main

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    after = sorted(path.name for path in repo.iterdir())
    assert before == after
    out = capsys.readouterr().out
    assert "Nothing was changed" in out
    assert "Google Sheet" in out
    assert SECRET not in out
