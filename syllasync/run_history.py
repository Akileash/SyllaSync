"""Persistent run history and ``python main.py --status``.

The log stores timestamps, duration, item counts, warnings, and errors.
It rotates by size and is scrubbed of tokens, webhooks, and keys.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import BASE_DIR
from .safe_text import redact_text

logger = logging.getLogger("syllasync.run_history")

MAX_LOG_BYTES = 128 * 1024
RECENT_RUNS = 5
MISSED_AFTER = timedelta(hours=26)
HISTORY_NAME = "run_history.jsonl"


def log_dir() -> Path:
    """Directory for run history, alert state, and the local alert log."""
    return BASE_DIR / "logs"


def history_path() -> Path:
    return log_dir() / HISTORY_NAME


def history_backup_path() -> Path:
    return log_dir() / f"{HISTORY_NAME}.1"


def alert_log_path() -> Path:
    return log_dir() / "alerts.log"


def alert_state_path() -> Path:
    return log_dir() / "alert_state.json"


def _safe_int(value: object) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def _clean_lines(values: object, *, limit: int = 20) -> list[str]:
    if not isinstance(values, list):
        return []
    cleaned: list[str] = []
    for value in values:
        text = redact_text(value, limit=300).replace("\n", " ").strip()
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def sanitize_record(record: dict) -> dict:
    """Return a JSON-safe record with secrets removed."""
    status = "success" if str(record.get("status") or "") == "success" else "failed"
    try:
        duration = float(record.get("duration_seconds") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration < 0:
        duration = 0.0
    timestamp = str(record.get("timestamp") or "").strip()
    if not timestamp:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    steps = []
    for step in record.get("failed_steps") or []:
        text = str(step or "").strip()
        if text and text not in steps:
            steps.append(text)
    clean = {
        "timestamp": timestamp,
        "duration_seconds": round(duration, 3),
        "status": status,
        "added": _safe_int(record.get("added")),
        "updated": _safe_int(record.get("updated")),
        "skipped": _safe_int(record.get("skipped")),
        "warnings": _clean_lines(record.get("warnings")),
        "errors": _clean_lines(record.get("errors")),
        "failed_steps": steps,
    }
    blob = json.dumps(clean, ensure_ascii=True)
    redacted = redact_text(blob, limit=100_000)
    if redacted != blob:
        try:
            parsed = json.loads(redacted)
        except json.JSONDecodeError:
            return clean
        if isinstance(parsed, dict):
            return parsed
    return clean


def append_line(path: Path, line: str, *, max_bytes: int | None = None) -> None:
    """Append one line, rotating the file to ``*.1`` when it would exceed *max_bytes*."""
    if max_bytes is None:
        max_bytes = MAX_LOG_BYTES
    path.parent.mkdir(parents=True, exist_ok=True)
    text = line if line.endswith("\n") else line + "\n"
    encoded = text.encode("utf-8")
    size = path.stat().st_size if path.exists() else 0
    if size and size + len(encoded) > max_bytes:
        backup = Path(str(path) + ".1")
        if backup.exists():
            backup.unlink()
        path.replace(backup)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


def append_run(record: dict) -> dict:
    """Sanitize and append one run. Returns the stored record."""
    clean = sanitize_record(record)
    line = json.dumps(clean, ensure_ascii=True, separators=(",", ":"))
    append_line(history_path(), line)
    return clean


def load_runs() -> list[dict]:
    """Return stored runs, oldest first. Unreadable lines are skipped."""
    records: list[dict] = []
    for path in (history_backup_path(), history_path()):
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("Could not read %s: %s", path.name, redact_text(exc))
            continue
        for line in raw.splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                item = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                records.append(item)
    return records


def parse_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def last_success_time(runs: list[dict] | None = None) -> datetime | None:
    if runs is None:
        runs = load_runs()
    for record in reversed(runs):
        if record.get("status") == "success":
            return parse_timestamp(record.get("timestamp"))
    return None


def missed_run(last_success: datetime | None, now: datetime) -> bool:
    """True when a recorded success is more than 26 hours before *now*."""
    if last_success is None:
        return False
    if last_success.tzinfo is None:
        last_success = last_success.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now - last_success > MISSED_AFTER


def status_exit_code(runs: list[dict]) -> int:
    """1 when the newest run failed. No history is not a failure."""
    if not runs:
        return 0
    return 0 if runs[-1].get("status") == "success" else 1


def _format_stamp(value: object) -> str:
    parsed = parse_timestamp(value)
    if parsed is None:
        return str(value or "")
    return parsed.strftime("%Y-%m-%d %H:%M UTC")


def item_counts(
    existing_due: dict[str, str],
    merged_due: dict[str, str],
    discarded: int,
) -> dict[str, int]:
    """Sheet item counts: new ids, due-date changes, and discarded duplicates."""
    old = set(existing_due)
    new = set(merged_due)
    updated = sum(1 for task_id in old & new if existing_due.get(task_id) != merged_due.get(task_id))
    return {
        "added": len(new - old),
        "updated": updated,
        "skipped": max(0, int(discarded)),
    }


def due_map(frame: object) -> dict[str, str]:
    """Map Task_ID to Due Date. Empty when the frame has no task ids."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    columns = getattr(frame, "columns", [])
    if "Task_ID" not in columns:
        return {}
    due_name = "Due Date" if "Due Date" in columns else ""
    mapping: dict[str, str] = {}
    for row in frame.to_dict(orient="records"):  # type: ignore[attr-defined]
        task_id = str(row.get("Task_ID") or "").strip()
        if not task_id:
            continue
        mapping[task_id] = str(row.get(due_name) or "").strip() if due_name else ""
    return mapping


def attach_counts(frame: object, counts: dict) -> None:
    attrs = getattr(frame, "attrs", None)
    if not isinstance(attrs, dict):
        return
    frame.attrs["syllasync_counts"] = {  # type: ignore[attr-defined]
        "added": _safe_int(counts.get("added")),
        "updated": _safe_int(counts.get("updated")),
        "skipped": _safe_int(counts.get("skipped")),
    }


def _ready(value: object) -> bool:
    from .config import is_placeholder

    text = str(value or "").strip()
    return bool(text) and not is_placeholder(text)


def _calendar_configured() -> bool:
    from . import config

    calendar_id = config.GOOGLE_CALENDAR_ID
    if not _ready(calendar_id) or not config.CREDENTIALS_PATH.is_file():
        return False
    lowered = calendar_id.lower()
    if "calendar.google.com" in lowered or lowered.endswith(".ics") or lowered.startswith("http"):
        return False
    return True


def config_health() -> list[tuple[str, str]]:
    """Local configuration health. Does not call Canvas, Google, or Discord."""
    from . import config

    if (
        _ready(config.CANVAS_URL)
        and _ready(config.CANVAS_TOKEN)
        and config.CANVAS_URL.lower().startswith(("http://", "https://"))
    ):
        canvas = "reachable"
    else:
        canvas = "not configured"

    if _ready(config.GOOGLE_SHEET_ID) and config.CREDENTIALS_PATH.is_file():
        sheet = "reachable"
    else:
        sheet = "not configured"

    if not config.SYNC_CALENDAR:
        calendar = "disabled (SYNC_CALENDAR=0)"
    elif _calendar_configured():
        calendar = "enabled"
    else:
        calendar = "disabled (not configured)"

    webhook = config.DISCORD_WEBHOOK_URL
    if not config.SYNC_DISCORD:
        discord = "disabled (SYNC_DISCORD=0)"
    elif _ready(webhook) and "/api/webhooks/" in webhook.lower():
        discord = "enabled"
    else:
        discord = "disabled (not configured)"

    return [
        ("Canvas", canvas),
        ("Sheet", sheet),
        ("Calendar", calendar),
        ("Discord", discord),
    ]


def format_status(
    runs: list[dict],
    health: list[tuple[str, str]],
    *,
    now: datetime,
) -> str:
    """Plain-text status. Callers must already have redacted run records."""
    success = last_success_time(runs)
    if success is None:
        success_line = "Last success: none"
    else:
        success_line = f"Last success: {_format_stamp(success.isoformat())}"
    if not runs:
        last_line = "Last run: none"
        missed_line = "Missed run: no"
    else:
        last = runs[-1]
        last_line = f"Last run: {last.get('status', 'failed')} ({_format_stamp(last.get('timestamp'))})"
        missed = missed_run(success, now)
        missed_line = "Missed run: yes" if missed else "Missed run: no"

    lines = [
        "SyllaSync status",
        "",
        success_line,
        last_line,
        missed_line,
        "",
        "Recent runs:",
    ]
    if not runs:
        lines.append("  (no runs yet)")
    else:
        recent = list(reversed(runs[-RECENT_RUNS:]))
        for record in recent:
            duration = record.get("duration_seconds") or 0
            try:
                duration_text = f"{float(duration):.1f}s"
            except (TypeError, ValueError):
                duration_text = "0.0s"
            steps = record.get("failed_steps") or []
            step_text = f"  steps={','.join(str(step) for step in steps)}" if steps else ""
            lines.append(
                "  {stamp}  {status:<7}  {duration:>6}  "
                "added={added} updated={updated} skipped={skipped}{steps}".format(
                    stamp=_format_stamp(record.get("timestamp")),
                    status=str(record.get("status") or "failed"),
                    duration=duration_text,
                    added=_safe_int(record.get("added")),
                    updated=_safe_int(record.get("updated")),
                    skipped=_safe_int(record.get("skipped")),
                    steps=step_text,
                )
            )
            errors = record.get("errors") or []
            if errors:
                lines.append(f"      error: {errors[0]}")
    lines.extend(["", "Config health:"])
    for name, state in health:
        lines.append(f"  {name}: {state}")
    return "\n".join(lines)


def run_status(*, now: datetime | None = None) -> int:
    """Print status, send a due alert at most once, and return the exit code."""
    now = now or datetime.now(timezone.utc)
    runs = load_runs()
    print(format_status(runs, config_health(), now=now))
    from .alerts import consider_status_alert

    consider_status_alert(runs, now)
    return status_exit_code(runs)


class PipelineRun:
    """In-memory outcome of one live sync, written when the run finishes."""

    def __init__(self, *, dry_run: bool) -> None:
        self.dry_run = dry_run
        self.started = time.perf_counter()
        self.started_at = datetime.now(timezone.utc)
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.failed_steps: list[str] = []
        self.added = 0
        self.updated = 0
        self.skipped = 0
        self.status = "success"
        self.finished = False
        self.have_sheet_counts = False
        self.missed_before = False
        self.previous_success: datetime | None = None
        self._closed = False

    def note_schedule_gap(self) -> None:
        self.previous_success = last_success_time()
        self.missed_before = missed_run(self.previous_success, self.started_at)

    def warn(self, message: object) -> None:
        text = redact_text(message, limit=300).replace("\n", " ").strip()
        if text and text not in self.warnings:
            self.warnings.append(text)

    def fail(self, step: str, message: object) -> None:
        self.status = "failed"
        label = str(step or "").strip() or "unknown"
        if label not in self.failed_steps:
            self.failed_steps.append(label)
        text = redact_text(message, limit=300).replace("\n", " ").strip()
        if text and text not in self.errors:
            self.errors.append(text)

    def apply_sheet_counts(self, counts: object) -> None:
        if not isinstance(counts, dict):
            return
        self.added = _safe_int(counts.get("added"))
        self.updated = _safe_int(counts.get("updated"))
        self.skipped = _safe_int(counts.get("skipped"))
        self.have_sheet_counts = True

    def apply_calendar_counts(self, counts: object) -> None:
        if not isinstance(counts, dict) or self.have_sheet_counts:
            return
        created = counts.get("created", counts.get("added"))
        self.added = _safe_int(created)
        self.updated = _safe_int(counts.get("updated"))
        self.skipped = _safe_int(counts.get("unchanged"))

    def to_record(self) -> dict:
        duration = max(0.0, time.perf_counter() - self.started)
        return sanitize_record(
            {
                "timestamp": self.started_at.isoformat(timespec="seconds"),
                "duration_seconds": duration,
                "status": self.status,
                "added": self.added,
                "updated": self.updated,
                "skipped": self.skipped,
                "warnings": list(self.warnings),
                "errors": list(self.errors),
                "failed_steps": list(self.failed_steps),
            }
        )

    def close(self) -> None:
        """Append the run and alert. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        if self.dry_run:
            return
        if self.status == "success" and not self.finished:
            return
        record = self.to_record()
        try:
            append_run(record)
        except OSError as exc:
            logger.error("Could not write run history: %s", redact_text(exc))
            return
        try:
            from .alerts import clear_alert_streak, failure_message, maybe_alert, missed_message

            if self.status == "success":
                if self.missed_before and self.previous_success is not None:
                    maybe_alert("missed", missed_message(self.previous_success, self.started_at))
                clear_alert_streak()
            else:
                maybe_alert("failed", failure_message(record, missed_before=self.missed_before))
        except Exception as exc:  # noqa: BLE001 — alert must not hide the run result
            logger.error("Could not send the run alert: %s", redact_text(exc))
