"""Live, read-only health checks for a configured SyllaSync install.

Runs the offline --check first, then probes each configured service.
Never writes to Sheets, Calendar, or Discord, and never prints secrets.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .config import (
    CANVAS_TOKEN,
    CANVAS_URL,
    DISCORD_WEBHOOK_URL,
    GOOGLE_CALENDAR_ID,
    GOOGLE_SHEET_ID,
    SHEET_TAB_NAME,
    SYNC_CALENDAR,
    SYNC_DISCORD,
    format_config_report,
    is_placeholder,
    validate_env,
)
from .safe_text import redact_text


@dataclass
class ProbeResult:
    name: str
    status: str  # pass, skip, fail
    message: str
    required: bool = False


def _ready(value: str) -> bool:
    text = str(value or "").strip()
    return bool(text) and not is_placeholder(text)


def probe_canvas(
    *,
    list_courses: Callable[[], int] | None = None,
) -> ProbeResult:
    if not _ready(CANVAS_URL) or not _ready(CANVAS_TOKEN):
        return ProbeResult(
            "Canvas",
            "fail",
            "Canvas is not configured. Set CANVAS_URL and CANVAS_TOKEN, then re-run --doctor.",
            required=True,
        )
    try:
        count = list_courses() if list_courses is not None else _live_canvas_course_count()
    except Exception as exc:  # noqa: BLE001
        return ProbeResult(
            "Canvas",
            "fail",
            "Canvas rejected the token or could not be reached. "
            "In Canvas open Account, Settings, New Access Token, then update .env. "
            f"Details: {redact_text(exc)}",
            required=True,
        )
    return ProbeResult(
        "Canvas",
        "pass",
        f"Canvas accepted the token and listed {count} active course(s).",
        required=True,
    )


def _live_canvas_course_count() -> int:
    from canvasapi import Canvas

    from .canvas_module import _list_courses

    return len(_list_courses(Canvas(CANVAS_URL, CANVAS_TOKEN)))


def probe_sheet(
    *,
    open_tab: Callable[[], str] | None = None,
) -> ProbeResult:
    if not _ready(GOOGLE_SHEET_ID):
        return ProbeResult(
            "Sheet",
            "fail",
            "GOOGLE_SHEET_ID is missing. Copy the template, then put the Sheet id in .env.",
            required=True,
        )
    try:
        title = open_tab() if open_tab is not None else _live_open_sheet_tab()
    except Exception as exc:  # noqa: BLE001
        text = redact_text(exc).lower()
        hint = (
            "Share the Sheet with the service-account email as Editor, "
            "or sign in with OAuth using an account that can edit it."
        )
        if "not found" in text or "worksheet" in text:
            hint = (
                f"Create the {SHEET_TAB_NAME} tab from the template in "
                "examples/syllasync-sheet-template.xlsx."
            )
        return ProbeResult(
            "Sheet",
            "fail",
            f"Could not open the Sheet. {hint} Details: {redact_text(exc)}",
            required=True,
        )
    return ProbeResult(
        "Sheet",
        "pass",
        f"Opened the Sheet and found tab {title}.",
        required=True,
    )


def _live_open_sheet_tab() -> str:
    from .google_sheets_module import _authenticate, _open_spreadsheet

    spreadsheet = _open_spreadsheet(_authenticate())
    worksheet = spreadsheet.worksheet(SHEET_TAB_NAME)
    return str(worksheet.title)


def probe_calendar(
    *,
    see_calendar: Callable[[], None] | None = None,
) -> ProbeResult:
    if not SYNC_CALENDAR:
        return ProbeResult("Calendar", "skip", "Calendar skipped: SYNC_CALENDAR=0.")
    if not _ready(GOOGLE_CALENDAR_ID):
        return ProbeResult(
            "Calendar",
            "skip",
            "Calendar skipped: GOOGLE_CALENDAR_ID is not set.",
        )
    try:
        if see_calendar is not None:
            see_calendar()
        else:
            _live_see_calendar()
    except Exception as exc:  # noqa: BLE001
        return ProbeResult(
            "Calendar",
            "fail",
            "Could not open the calendar. Share it with the service-account email "
            "(Make changes to events), or sign in with OAuth. "
            f"Details: {redact_text(exc)}",
        )
    return ProbeResult("Calendar", "pass", "Opened the configured calendar.")


def _live_see_calendar() -> None:
    from .google_calendar_module import GOOGLE_CALENDAR_ID as calendar_id
    from .google_calendar_module import _authenticate

    service = _authenticate()
    service.calendars().get(calendarId=calendar_id).execute()


def probe_discord(
    *,
    check_webhook: Callable[[], None] | None = None,
) -> ProbeResult:
    if not SYNC_DISCORD:
        return ProbeResult("Discord", "skip", "Discord skipped: SYNC_DISCORD=0.")
    if not _ready(DISCORD_WEBHOOK_URL):
        return ProbeResult(
            "Discord",
            "skip",
            "Discord skipped: DISCORD_WEBHOOK_URL is not set.",
        )
    try:
        if check_webhook is not None:
            check_webhook()
        else:
            _live_check_webhook()
    except Exception as exc:  # noqa: BLE001
        return ProbeResult(
            "Discord",
            "fail",
            "Discord did not accept the webhook. Create a new webhook and update .env. "
            f"Details: {redact_text(exc)}",
        )
    return ProbeResult("Discord", "pass", "The Discord webhook looks valid.")


def _live_check_webhook() -> None:
    import requests

    if "/api/webhooks/" not in DISCORD_WEBHOOK_URL.lower():
        raise ValueError("DISCORD_WEBHOOK_URL does not look like a Discord webhook URL.")
    response = requests.get(DISCORD_WEBHOOK_URL, timeout=20)
    if response.status_code >= 400:
        raise ValueError(f"Discord webhook check failed (HTTP {response.status_code}).")


def run_doctor(
    *,
    print_fn: Callable[[str], None] | None = None,
    canvas_probe: Callable[[], ProbeResult] | None = None,
    sheet_probe: Callable[[], ProbeResult] | None = None,
    calendar_probe: Callable[[], ProbeResult] | None = None,
    discord_probe: Callable[[], ProbeResult] | None = None,
) -> int:
    """Run offline checks, then live read-only probes. Returns an exit code."""
    out = print_fn or (lambda msg: print(msg))
    issues = validate_env(
        require_google=True,
        require_canvas=True,
        require_calendar=False,
        require_discord=False,
        strict=False,
    )
    out(format_config_report(issues))
    if any(issue.level == "error" for issue in issues):
        out("Doctor stopped after the offline check. Fix the errors above, then re-run --doctor.")
        return 1

    probes = [
        canvas_probe or probe_canvas,
        sheet_probe or probe_sheet,
        calendar_probe or probe_calendar,
        discord_probe or probe_discord,
    ]
    failed_required = False
    out("Live checks (read-only):")
    for probe in probes:
        result = probe()
        label = result.status.upper()
        out(f"  [{label}] {result.name}: {result.message}")
        if result.status == "fail":
            failed_required = True
    if failed_required:
        out("Doctor found a problem. Nothing was written to the Sheet, Calendar, or Discord.")
        return 1
    out("Doctor passed. Preview a sync with: python main.py --all --dry-run")
    return 0
