"""Sylla Sync — consolidate Canvas + syllabus assignments into a live dashboard."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from .canvas_module import (
    STALE_YEAR_WARNINGS,
    CanvasFetchError,
    fetch_canvas_announcement_exams,
    fetch_canvas_assignments,
)
from .canvas_syllabus_module import download_syllabi_from_canvas
from .config import (
    ALLOWED_COURSES,
    BASE_DIR,
    CANVAS_TOKEN,
    CANVAS_URL,
    EXCEL_FILE_PATH,
    GOOGLE_SHEET_ID,
    format_config_report,
    is_placeholder,
    validate_env,
    warn_if_tzdata_old,
)
from .run_history import PipelineRun, run_status
from .safe_text import configure_stdio, redact_text
from .course_utils import parse_allowed_courses
from .discord_module import send_weekly_digest
from .export_dashboard import export_dashboard
from .google_sheets_module import (
    GoogleSheetPermissionError,
    load_from_google_sheet,
    push_from_records,
)
from .sheets_module import update_sheet
from .syllabus_module import SYLLABUS_PARSE_ISSUES, fetch_syllabus_assignments

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("syllasync")

DASHBOARD_PATH = BASE_DIR / "Sylla_Sync_Dashboard.xlsx"
ASSIGNMENTS_PATH = Path(EXCEL_FILE_PATH)
SYLLABI_DIR = BASE_DIR / "syllabi"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Sylla Sync — end-to-end sync of university workload to "
            "Excel/Google Sheets, Calendar, and Discord."
        )
    )
    parser.add_argument(
        "--google",
        action="store_true",
        help="Push to Google Sheets instead of exporting the local Excel dashboard.",
    )
    parser.add_argument(
        "--calendar",
        action="store_true",
        help=(
            "Push assignment due dates to Google Calendar. Skipped with a warning "
            "when GOOGLE_CALENDAR_ID is unset or SYNC_CALENDAR=0."
        ),
    )
    parser.add_argument(
        "--weekly",
        action="store_true",
        help=(
            "Send a Discord digest of tasks due in the next 7 days. Skipped with a "
            "warning when DISCORD_WEBHOOK_URL is unset or SYNC_DISCORD=0."
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help=(
            "Enable --google, --calendar, and --weekly together. Calendar and Discord "
            "are skipped when they are not configured."
        ),
    )
    parser.add_argument(
        "--course",
        metavar="NAME",
        help="Limit Canvas syllabus download to courses matching this name/code (e.g. 'COURSE 101').",
    )
    parser.add_argument(
        "--skip-canvas-download",
        action="store_true",
        help="Do not download syllabus PDFs from Canvas before parsing.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview Sheets/Calendar/Discord changes without mutating external state.",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help=(
            "Continue when Canvas fails and allow downstream writes from syllabus-only "
            "data (default: abort writes on Canvas outage)."
        ),
    )
    parser.add_argument(
        "--syllabus-only",
        action="store_true",
        help="Skip Canvas assignment fetch; parse local syllabi only (implies --allow-partial).",
    )

    parser.add_argument(
        "--setup",
        action="store_true",
        help=(
            "Interactive first-run setup: write .env from prompts. "
            "Does not print secret values or change credentials.json."
        ),
    )
    parser.add_argument(
        "--check",
        "--validate",
        action="store_true",
        dest="check",
        help=(
            "Report missing or placeholder configuration and exit. "
            "Does not call Canvas, Google, Gemini, or Discord, and does not print secret values."
        ),
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help=(
            "Print recent runs, the last success, and config health "
            "(Canvas, Sheet, Calendar, Discord), then exit. "
            "Exit code is 1 when the last run failed. Does not print secrets."
        ),
    )
    parser.add_argument(
        "--install-schedule",
        action="store_true",
        help=(
            "Register a daily job that runs main.py --all. Windows uses Task Scheduler. "
            "macOS uses launchd. Linux uses a systemd user timer, or cron if systemd is unavailable. "
            "Asks before installing on macOS and Linux."
        ),
    )
    parser.add_argument(
        "--print-only",
        action="store_true",
        help="With --install-schedule, print the schedule snippet and install nothing.",
    )
    parser.add_argument(
        "--uninstall-schedule",
        action="store_true",
        help="Remove the daily schedule this tool installed on this computer.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help=(
            "Run --check, then live read-only probes of Canvas, the Sheet, "
            "and Calendar or Discord when those are configured. Writes nothing."
        ),
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help=(
            "Remove local setup after confirmation: the Windows scheduled task, "
            "token.json, syllasync_daily.cmd, local Excel exports, and logs. "
            ".env, local.env, and credentials.json are deleted only if you agree. "
            "Does not change the Google Sheet, Calendar, or Discord."
        ),
    )
    parser.add_argument(
        "--time",
        default="18:00",
        metavar="HH:MM",
        help="Daily run time for --install-schedule / --daemon (24-hour HH:MM, default 18:00).",
    )
    parser.add_argument(
        "--task-name",
        default="SyllaSync Daily",
        help="Task Scheduler task name (default: 'SyllaSync Daily').",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help=(
            "Stay running and execute the --all pipeline once a day at --time, "
            "appending to logs/daily_sync.log (stdlib loop; no Task Scheduler)."
        ),
    )
    return parser.parse_args()


def apply_all_flag(args: argparse.Namespace) -> argparse.Namespace:
    """Expand --all into --google + --calendar + --weekly."""
    if args.all:
        args.google = True
        args.calendar = True
        args.weekly = True
    if args.syllabus_only:
        args.allow_partial = True
    return args


def count_syllabus_pdfs() -> int:
    """Count PDF files currently in syllabi/ (used for time estimates)."""
    if not SYLLABI_DIR.is_dir():
        return 0
    return sum(1 for _ in SYLLABI_DIR.rglob("*.pdf"))


def estimate_runtime(args: argparse.Namespace, pdf_count: int) -> tuple[int, int]:
    """
    Return (low_seconds, high_seconds) estimate for the active pipeline.

    Ranges match the documented per-step budgets.
    """
    low, high = 3, 5  # Canvas API scan

    parse_pdfs = pdf_count
    if not args.skip_canvas_download and parse_pdfs == 0:
        parse_pdfs = 1
    elif not args.skip_canvas_download:
        parse_pdfs = max(pdf_count, 1)
    low += 5 * parse_pdfs
    high += 10 * parse_pdfs

    if args.google:
        low += 2
        high += 4
    else:
        low += 2
        high += 5

    if args.calendar and calendar_skip_message() is None:
        low += 3
        high += 6

    if args.weekly and discord_skip_message() is None:
        low += 1
        high += 2

    return low, high


def print_preflight(args: argparse.Namespace) -> None:
    """Print active steps and estimated completion window before any API work."""
    pdf_count = count_syllabus_pdfs()
    low, high = estimate_runtime(args, pdf_count)

    steps = ["Canvas API scan", f"Syllabus PDF parsing ({pdf_count} file(s) on disk)"]
    if args.google:
        steps.append("Google Sheets update")
    else:
        steps.append("Local Excel dashboard")
    if args.calendar:
        if calendar_skip_message():
            steps.append("Google Calendar sync (skipped)")
        else:
            steps.append("Google Calendar sync")
    if args.weekly:
        if discord_skip_message():
            steps.append("Discord weekly digest (skipped)")
        else:
            steps.append("Discord weekly digest")
    if args.dry_run:
        steps.append("DRY-RUN (no external writes)")

    mode = "full pipeline" if args.all else "pipeline"
    print(
        f"\n[INFO] Starting Sylla Sync {mode}... "
        f"Estimated completion time: ~{low}-{high} seconds."
    )
    print("[INFO] Steps: " + " -> ".join(steps))
    if args.dry_run:
        print("[INFO] Dry-run mode: Sheets / Calendar / Discord will not be mutated.")
    print()
    logger.info(
        "Pre-flight estimate ~%d-%d s | steps: %s | dry_run=%s",
        low,
        high,
        " -> ".join(steps),
        args.dry_run,
    )


def fetch_all_data(
    *,
    allow_partial: bool,
    syllabus_only: bool,
    tracker: PipelineRun | None = None,
) -> tuple[list, list, bool]:
    """
    Fetch Canvas and syllabus records.

    Returns (canvas_rows, syllabus_rows, canvas_failed).
    Canvas failures abort the pipeline unless allow_partial / syllabus_only.
    """
    canvas_data: list = []
    canvas_failed = False
    if syllabus_only:
        logger.warning("Syllabus-only mode: skipping Canvas assignment fetch.")
        print("      Syllabus-only: Canvas assignment fetch skipped.")
    else:
        try:
            canvas_data = fetch_canvas_assignments()
        except CanvasFetchError as exc:
            canvas_failed = True
            logger.error("Canvas fetch failed loudly: %s", redact_text(exc))
            if not allow_partial:
                print(
                    f"[ERROR] Canvas outage / auth failure: {redact_text(exc)}\n"
                    "        Aborting downstream writes to avoid incomplete Sheets/"
                    "Calendar sync. Re-run with --allow-partial or --syllabus-only "
                    "to proceed with degraded data."
                )
                raise
            logger.warning(
                "Continuing with empty Canvas data (--allow-partial / --syllabus-only)."
            )
            print(
                f"      Warning: Canvas failed ({redact_text(exc)}); "
                "continuing with partial data."
            )
            if tracker is not None:
                tracker.warn(f"Canvas failed; continued with partial data. {exc}")
            canvas_data = []
        except Exception as exc:
            # Unexpected errors also fail loud unless partial allowed
            canvas_failed = True
            logger.error("Canvas fetch failed: %s", redact_text(exc))
            if not allow_partial:
                raise CanvasFetchError(redact_text(exc)) from exc
            if tracker is not None:
                tracker.warn(f"Canvas failed; continued with partial data. {exc}")
            canvas_data = []

    if STALE_YEAR_WARNINGS:
        if tracker is not None:
            tracker.warn(
                f"{len(STALE_YEAR_WARNINGS)} Canvas assignment(s) have a stale-year due date."
            )
        print(
            f"      Warning: {len(STALE_YEAR_WARNINGS)} Canvas assignment(s) have a "
            "stale-year due date (not converted):"
        )
        for item in STALE_YEAR_WARNINGS:
            print(f"        - {item['Course']} '{item['Task']}' due_at={item['due_at']}")
            hint = item.get("hint")
            if hint:
                print(f"          {hint}")

    try:
        syllabus_data = fetch_syllabus_assignments()
    except Exception as exc:
        logger.error("Syllabus parsing failed: %s", redact_text(exc))
        if tracker is not None:
            tracker.fail("parse", exc)
        syllabus_data = []

    if not syllabus_only:
        # Exam dates that only appear in Canvas announcements. Best-effort:
        # failures are logged and never abort the pipeline. Announcement rows
        # go first so a dated announcement wins over an undated syllabus row.
        try:
            announcement_rows = fetch_canvas_announcement_exams()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Canvas announcement scan failed: %s", redact_text(exc))
            if tracker is not None:
                tracker.warn(f"Canvas announcement scan failed: {exc}")
            announcement_rows = []
        if announcement_rows:
            print(f"      Announcements: {len(announcement_rows)} exam date(s) found.")
            syllabus_data = list(announcement_rows) + list(syllabus_data)

    if not canvas_data and not syllabus_data:
        logger.warning("No data retrieved from any source.")

    return canvas_data, syllabus_data, canvas_failed


def export_to_excel_dashboard(canvas_data: list, syllabus_data: list):
    """
    Merge into assignments.xlsx, then build the polished local dashboard workbook.

    Returns:
        Cleaned DataFrame written to Sylla_Sync_Dashboard.xlsx.
    """
    update_sheet(canvas_data, syllabus_data)
    logger.info("Building local dashboard at %s", DASHBOARD_PATH.resolve())
    return export_dashboard(ASSIGNMENTS_PATH, DASHBOARD_PATH)


def export_to_google_sheet(
    canvas_data: list,
    syllabus_data: list,
    *,
    dry_run: bool = False,
):
    """
    Load existing Google Sheet data, merge new records, and push the dashboard.

    Returns:
        Prepared DataFrame written to Google Sheets.
    """
    existing = load_from_google_sheet(dry_run=dry_run)
    logger.info("Loaded %d existing row(s) from Google Sheet for merge.", len(existing))
    return push_from_records(
        canvas_data, syllabus_data, existing_df=existing, dry_run=dry_run
    )



def _value_ready(value: str) -> bool:
    return bool(str(value or "").strip()) and not is_placeholder(value)


def canvas_ready() -> bool:
    return (
        _value_ready(CANVAS_URL)
        and _value_ready(CANVAS_TOKEN)
        and CANVAS_URL.lower().startswith(("http://", "https://"))
    )


def google_sheets_ready() -> bool:
    return _value_ready(GOOGLE_SHEET_ID) and (BASE_DIR / "credentials.json").is_file()


def google_calendar_ready() -> bool:
    from . import config

    calendar_id = config.GOOGLE_CALENDAR_ID
    if not _value_ready(calendar_id) or not config.CREDENTIALS_PATH.is_file():
        return False
    lowered = calendar_id.lower()
    if "calendar.google.com" in lowered or lowered.endswith(".ics") or lowered.startswith("http"):
        return False
    return True


def discord_ready() -> bool:
    from . import config

    webhook = config.DISCORD_WEBHOOK_URL
    return _value_ready(webhook) and "/api/webhooks/" in webhook.lower()


def calendar_skip_message() -> str | None:
    """Why Calendar will not run, or None when it should.

    The sentence names the setting only. It never includes the calendar ID.
    """
    from . import config

    if not config.SYNC_CALENDAR:
        return "Google Calendar skipped: SYNC_CALENDAR=0."
    if google_calendar_ready():
        return None
    if not _value_ready(config.GOOGLE_CALENDAR_ID):
        return (
            "Google Calendar skipped: GOOGLE_CALENDAR_ID is missing or still a placeholder."
        )
    return (
        "Google Calendar skipped: GOOGLE_CALENDAR_ID or credentials.json "
        "is missing or still a placeholder."
    )


def discord_skip_message() -> str | None:
    """Why Discord will not run, or None when it should.

    The sentence never includes the webhook URL.
    """
    from . import config

    if not config.SYNC_DISCORD:
        return "Discord skipped: SYNC_DISCORD=0. The webhook was not logged."
    if discord_ready():
        return None
    return (
        "Discord skipped: DISCORD_WEBHOOK_URL is missing or still a placeholder. "
        "The URL was not logged."
    )


def env_requirements(args: argparse.Namespace) -> dict[str, bool]:
    """Hard requirements for this invocation.

    Calendar and Discord are optional. They are required only when that step
    is requested, its SYNC_* flag is on, and a non-placeholder value is set,
    so a bad value is still reported. A blank value is a warning and the step
    is skipped.
    """
    from . import config

    return {
        "require_google": bool(args.google),
        "require_calendar": bool(
            args.calendar and config.SYNC_CALENDAR and _value_ready(config.GOOGLE_CALENDAR_ID)
        ),
        "require_discord": bool(
            args.weekly and config.SYNC_DISCORD and _value_ready(config.DISCORD_WEBHOOK_URL)
        ),
        "require_canvas": not bool(args.syllabus_only),
    }


def _in_memory_frame(canvas_data: list, syllabus_data: list, *, dry_run: bool = True):
    """Merge sources without reading or writing Excel / Google Sheets."""
    import pandas as pd

    from .dedupe_module import print_dedup_stats
    from .sheets_module import incoming_from_sources, merge_tracker

    incoming, stats = incoming_from_sources(canvas_data, syllabus_data, dry_run=dry_run)
    print_dedup_stats(stats)
    return merge_tracker(pd.DataFrame(), incoming, dry_run=dry_run)


def calendar_prune_enabled(*, canvas_failed: bool, sheet_degraded: bool) -> bool:
    """
    Keep the existing delete step only when this run saw a full source set.

    A failed Canvas fetch or a Sheet that could not be read must not delete
    events that are simply missing from the partial data.
    """
    return not canvas_failed and not sheet_degraded


def main() -> None:
    configure_stdio()
    args = apply_all_flag(parse_args())

    if args.reset:
        from .local_reset import run_reset

        raise SystemExit(
            run_reset(
                Path(__file__).resolve().parent.parent,
                task_name=args.task_name,
            )
        )

    if args.setup:
        from .setup_wizard import run_setup

        raise SystemExit(run_setup(Path(__file__).resolve().parent.parent))

    if args.status:
        raise SystemExit(run_status())

    if args.doctor:
        from .doctor import run_doctor

        raise SystemExit(run_doctor())

    # Early schedule dispatch: install/uninstall exit; daemon loops.
    if args.install_schedule or args.uninstall_schedule or args.daemon:
        from .schedule_installer import (
            default_daemon_run_fn,
            install_schedule,
            run_daemon,
            uninstall_schedule,
        )

        if args.install_schedule:
            raise SystemExit(
                install_schedule(
                    time=args.time,
                    task_name=args.task_name,
                    print_only=bool(args.print_only),
                )
            )
        if args.uninstall_schedule:
            raise SystemExit(uninstall_schedule(task_name=args.task_name))

        run_daemon(
            time=args.time,
            run_fn=default_daemon_run_fn(
                python_exe=sys.executable,
                repo_dir=Path(__file__).resolve().parent.parent,
            ),
        )
        return

    session = PipelineRun(dry_run=bool(args.dry_run))
    try:
        code = _sync_main(args, session)
    finally:
        session.close()
    if code:
        raise SystemExit(code)


def _config_step(name: str) -> str:
    """Map a config key to a pipeline step name for failure alerts."""
    key = name.upper()
    if "CANVAS" in key:
        return "Canvas"
    if "CALENDAR" in key:
        return "Calendar"
    if "DISCORD" in key:
        return "Discord"
    if any(token in key for token in ("SHEET", "CREDENTIAL", "EXCEL", "GOOGLE")):
        return "Sheet"
    return "Canvas"


def _sync_main(args: argparse.Namespace, session: PipelineRun) -> int:
    if not args.check:
        warn_if_tzdata_old()
    reqs = env_requirements(args)
    if args.check:
        issues = validate_env(
            require_discord=reqs["require_discord"],
            require_google=reqs["require_google"],
            require_calendar=reqs["require_calendar"],
            require_canvas=reqs["require_canvas"],
            strict=False,
        )
        print(format_config_report(issues))
        raise SystemExit(1 if any(issue.level == "error" for issue in issues) else 0)
    live = not args.dry_run
    issues = validate_env(
        require_discord=reqs["require_discord"] and live,
        require_google=reqs["require_google"] and live,
        require_calendar=reqs["require_calendar"] and live,
        require_canvas=reqs["require_canvas"] and live,
        strict=False,
    )
    if live:
        session.note_schedule_gap()
    if args.dry_run and any(issue.level == "error" for issue in issues):
        print(format_config_report(issues))
        print(
            "[INFO] Dry-run will skip live services that are not configured. "
            "Nothing is written to Sheets, Calendar, or Discord."
        )
    elif live and any(issue.level == "error" for issue in issues):
        for issue in issues:
            if issue.level == "error":
                session.fail(_config_step(issue.name), issue.message)
        print(format_config_report(issues), file=sys.stderr)
        sys.exit(1)

    started = time.perf_counter()
    session.started = started
    print_preflight(args)

    allowed_courses = parse_allowed_courses(ALLOWED_COURSES)
    if allowed_courses:
        logger.info("Course filter active: %s", ", ".join(allowed_courses))

    try:
        from .schedule_module import enrolled_courses, lab_sections, load_schedule

        schedule = load_schedule()
        if schedule.get("sections"):
            labs = lab_sections()
            logger.info(
                "Schedule loaded (%s): %s | labs: %s",
                schedule.get("term") or "term ?",
                ", ".join(enrolled_courses()),
                ", ".join(f"{s['course']} {s['section']}" for s in labs) or "none",
            )
            print(
                f"      Schedule: {schedule.get('term')} — "
                f"{len(schedule['sections'])} section(s), "
                f"{len(labs)} lab(s)."
            )
    except Exception as exc:
        logger.warning("Could not load schedule.json: %s", exc)

    # ------------------------------------------------------------------
    # 1. Canvas API & Syllabus Extraction
    # ------------------------------------------------------------------
    print("[1/4] Canvas API & syllabus extraction...")
    logger.info("Step 1/4 — Canvas API & syllabus extraction")

    skip_canvas = bool(args.syllabus_only)
    if not skip_canvas and not canvas_ready():
        if not args.dry_run:
            session.fail(
                "Canvas",
                "CANVAS_URL or CANVAS_TOKEN is missing or still a placeholder.",
            )
            print(
                "[ERROR] CANVAS_URL or CANVAS_TOKEN is missing or still a placeholder. "
                "Run: python main.py --check"
            )
            sys.exit(1)
        print(
            "      [dry-run] Canvas skipped (CANVAS_URL or CANVAS_TOKEN missing or "
            "still a placeholder). Using local syllabus PDFs only."
        )
        skip_canvas = True

    if not args.skip_canvas_download and not skip_canvas:
        try:
            downloaded = download_syllabi_from_canvas(
                course_filter=args.course,
                allowed_courses=allowed_courses or None,
            )
            if downloaded:
                logger.info(
                    "Downloaded %d syllabus/schedule PDF(s) from Canvas.",
                    len(downloaded),
                )
                print(f"      Downloaded {len(downloaded)} PDF(s) from Canvas.")
        except CanvasFetchError as exc:
            logger.error("Canvas syllabus download failed: %s", redact_text(exc))
            if not (args.allow_partial or args.dry_run):
                session.fail("Canvas", exc)
                print(f"[ERROR] Canvas syllabus download failed: {redact_text(exc)}")
                sys.exit(1)
            print(f"      Warning: syllabus download failed ({redact_text(exc)})")
            if not args.dry_run:
                session.warn(f"Canvas syllabus download failed: {exc}")
        except Exception as exc:
            logger.warning("Canvas syllabus download failed: %s", redact_text(exc))
            print(f"      Warning: syllabus download failed ({redact_text(exc)})")
            if not args.dry_run:
                session.warn(f"Canvas syllabus download failed: {exc}")

    try:
        canvas_data, syllabus_data, canvas_failed = fetch_all_data(
            allow_partial=args.allow_partial or args.dry_run,
            syllabus_only=skip_canvas,
            tracker=None if args.dry_run else session,
        )
        if skip_canvas:
            canvas_failed = True
    except CanvasFetchError as exc:
        session.fail("Canvas", exc)
        sys.exit(1)

    if SYLLABUS_PARSE_ISSUES:
        if not args.dry_run:
            session.warn(
                f"{len(SYLLABUS_PARSE_ISSUES)} syllabus file(s) could not be read fully."
            )
        print(
            f"      Warning: {len(SYLLABUS_PARSE_ISSUES)} syllabus file(s) could not be read fully:"
        )
        for item in SYLLABUS_PARSE_ISSUES:
            print(f"        - {item['file']}: {item['reason']}")

    sheet_degraded = canvas_failed

    print("      Sources fetched — running dedupe engine...")

    # ------------------------------------------------------------------
    # 2. Google Sheets (--google) or local Excel dashboard
    # ------------------------------------------------------------------
    print("[2/4] Export / dashboard update...")
    logger.info("Step 2/4 — %s", "Google Sheets" if args.google else "Excel dashboard")
    df = None
    sheet_degraded = canvas_failed
    failures: list[str] = []
    try:
        if args.google:
            if not google_sheets_ready():
                print(
                    "      [dry-run] Google Sheets skipped "
                    "(GOOGLE_SHEET_ID or credentials.json missing or still a placeholder). "
                    "Merging in memory only."
                )
                df = _in_memory_frame(canvas_data, syllabus_data, dry_run=args.dry_run)
                sheet_degraded = True
            else:
                print(
                    "      Pushing to Google Sheets..."
                    + (" (dry-run)" if args.dry_run else "")
                )
                df = export_to_google_sheet(
                    canvas_data, syllabus_data, dry_run=args.dry_run
                )
                print(
                    f"      Google Sheets "
                    f"{'previewed' if args.dry_run else 'updated'} ({len(df)} row(s))."
                )
        else:
            if args.dry_run:
                print("      [dry-run] Local Excel write skipped; merging in-memory only.")
                df = _in_memory_frame(canvas_data, syllabus_data, dry_run=args.dry_run)
            else:
                print("      Building local Excel dashboard...")
                df = export_to_excel_dashboard(canvas_data, syllabus_data)
            print(f"      Excel dashboard ready ({len(df)} row(s)).")
    except GoogleSheetPermissionError as exc:
        message = redact_text(exc)
        logger.error("Google Sheets export failed: %s", message)
        print(f"[ERROR] Google Sheets: {message}")
        print("        Calendar and Discord will still run if they can.")
        if not args.dry_run:
            session.fail("Sheet", message)
        failures.append("Google Sheets")
        sheet_degraded = True
        try:
            df = _in_memory_frame(canvas_data, syllabus_data, dry_run=args.dry_run)
        except Exception as merge_exc:  # noqa: BLE001
            logger.error("In-memory merge failed: %s", redact_text(merge_exc))
            df = None
    except Exception as exc:  # noqa: BLE001
        target = "Google Sheets" if args.google else "Excel dashboard"
        message = redact_text(exc)
        logger.error("%s export failed: %s", target, message)
        print(f"[ERROR] {target} export failed: {message}")
        if not args.dry_run:
            session.fail("Sheet", message)
            failures.append(target)
            if not args.allow_partial:
                sys.exit(1)
        sheet_degraded = True
        try:
            df = _in_memory_frame(canvas_data, syllabus_data, dry_run=args.dry_run)
        except Exception as merge_exc:  # noqa: BLE001
            logger.error("In-memory merge failed: %s", redact_text(merge_exc))
            df = None

    if df is not None and not args.dry_run:
        attrs = getattr(df, "attrs", None)
        if isinstance(attrs, dict):
            session.apply_sheet_counts(attrs.get("syllasync_counts"))

    # ------------------------------------------------------------------
    # 3. Google Calendar Sync (--calendar)
    # ------------------------------------------------------------------
    if args.calendar:
        print("[3/4] Google Calendar sync...")
        logger.info("Step 3/4 — Google Calendar sync")
        skip_calendar = calendar_skip_message()
        if skip_calendar:
            logger.warning("%s", skip_calendar)
            print(f"      {skip_calendar}")
            if not args.dry_run:
                session.warn(skip_calendar)
        elif df is None:
            print("      Calendar skipped because there is no assignment table to sync.")
            failures.append("Google Calendar")
            if not args.dry_run:
                session.fail(
                    "Calendar",
                    "Calendar skipped because there is no assignment table to sync.",
                )
        else:
            from .google_calendar_module import (
                GoogleCalendarPermissionError,
                push_to_google_calendar,
            )
            prune = calendar_prune_enabled(
                canvas_failed=canvas_failed, sheet_degraded=sheet_degraded
            )
            try:
                counts = push_to_google_calendar(
                    df, dry_run=args.dry_run, prune=prune
                )
                print(
                    f"[INFO] Calendar: {counts.get('created', counts.get('added', 0))} created, "
                    f"{counts.get('updated', 0)} updated, "
                    f"{counts.get('unchanged', 0)} unchanged, "
                    f"{counts.get('deleted', 0)} deleted"
                )
                if not args.dry_run:
                    session.apply_calendar_counts(counts)
            except GoogleCalendarPermissionError as exc:
                logger.error("Google Calendar permission error: %s", redact_text(exc))
                print(f"[ERROR] Google Calendar: {redact_text(exc)}")
                failures.append("Google Calendar")
                if not args.dry_run:
                    session.fail("Calendar", exc)
                    sys.exit(1)
            except Exception as exc:  # noqa: BLE001
                logger.error("Google Calendar sync failed: %s", redact_text(exc))
                print(f"[ERROR] Google Calendar sync failed: {redact_text(exc)}")
                failures.append("Google Calendar")
                if not args.dry_run:
                    session.fail("Calendar", exc)
                    sys.exit(1)
    else:
        print("[3/4] Google Calendar sync... skipped (pass --calendar)")

    # ------------------------------------------------------------------
    # 4. Discord Weekly Digest (--weekly)
    # ------------------------------------------------------------------
    if args.weekly:
        print("[4/4] Discord weekly digest...")
        logger.info("Step 4/4 — Discord weekly digest")
        skip_discord = discord_skip_message()
        if skip_discord:
            logger.warning("%s", skip_discord)
            print(f"      {skip_discord}")
            if not args.dry_run:
                session.warn(skip_discord)
        elif df is None:
            print("      Discord skipped because there is no assignment table.")
            failures.append("Discord")
            if not args.dry_run:
                session.fail("Discord", "Discord skipped because there is no assignment table.")
        else:
            try:
                send_weekly_digest(df, dry_run=args.dry_run)
                print(
                    "      Discord digest "
                    + ("previewed." if args.dry_run else "sent.")
                )
            except Exception as exc:  # noqa: BLE001
                logger.error("Discord digest failed: %s", redact_text(exc))
                print(f"[ERROR] Discord digest failed: {redact_text(exc)}")
                failures.append("Discord")
                if not args.dry_run:
                    session.fail("Discord", exc)
                    sys.exit(1)
    else:
        print("[4/4] Discord weekly digest... skipped (pass --weekly)")

    elapsed = time.perf_counter() - started
    if session.status != "success" and not args.dry_run:
        print(f"\n[FAILED] Pipeline finished in {elapsed:.1f} seconds.\n")
        logger.error("Sylla Sync failed in %.1f seconds.", elapsed)
        session.finished = True
        sys.exit(1)
    status = "DRY-RUN complete" if args.dry_run else "SUCCESS"
    print(f"\n[{status}] Pipeline finished in {elapsed:.1f} seconds!\n")
    logger.info("Sylla Sync complete in %.1f seconds (dry_run=%s).", elapsed, args.dry_run)
    session.finished = True
    return 0


if __name__ == "__main__":
    main()
