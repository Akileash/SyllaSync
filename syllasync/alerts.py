"""One alert per failure streak when a sync fails or a run is missed.

Discord is used when it is configured and ``SYNC_DISCORD`` is on. Otherwise
the message is appended to ``logs/alerts.log`` and a desktop notification
is attempted. Messages are redacted before they are sent or written.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime, timezone

from .run_history import (
    alert_log_path,
    alert_state_path,
    append_line,
    last_success_time,
    missed_run,
)
from .safe_text import redact_text

logger = logging.getLogger("syllasync.alerts")

FIX_HINTS = {
    "Canvas": "Check CANVAS_URL and CANVAS_TOKEN, then run python main.py --check.",
    "parse": "Check the syllabus file named in the error, then run python main.py --status.",
    "Sheet": (
        "Check GOOGLE_SHEET_ID and credentials.json. "
        "Share the sheet with the service account if you use one."
    ),
    "Calendar": (
        "Check GOOGLE_CALENDAR_ID and credentials.json, "
        "or set SYNC_CALENDAR=0 to skip Calendar."
    ),
    "Discord": "Check DISCORD_WEBHOOK_URL, or set SYNC_DISCORD=0 to skip Discord.",
}


def discord_alert_configured() -> bool:
    """True when a Discord alert is allowed and the webhook looks usable."""
    from . import config
    from .config import is_placeholder

    if not config.SYNC_DISCORD:
        return False
    webhook = str(config.DISCORD_WEBHOOK_URL or "").strip()
    if not webhook or is_placeholder(webhook):
        return False
    return "/api/webhooks/" in webhook.lower()


def failure_message(record: dict, *, missed_before: bool = False) -> str:
    steps = [str(step) for step in record.get("failed_steps") or [] if str(step).strip()]
    errors = [str(item) for item in record.get("errors") or [] if str(item).strip()]
    summary = errors[0] if errors else "The sync failed."
    hints: list[str] = []
    for step in steps:
        hint = FIX_HINTS.get(step)
        if hint and hint not in hints:
            hints.append(hint)
    if not hints:
        hints.append("Run python main.py --status and python main.py --check.")
    lines = [
        "SyllaSync run failed.",
        f"Step: {', '.join(steps) if steps else 'unknown'}",
        f"Error: {summary}",
        "Fix: " + " ".join(hints),
    ]
    if missed_before:
        lines.append("The previous success was more than 26 hours ago.")
    return redact_text("\n".join(lines), limit=1500)


def missed_message(last_success: datetime, now: datetime) -> str:
    if last_success.tzinfo is None:
        last_success = last_success.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    elapsed_hours = (now - last_success).total_seconds() / 3600
    stamp = last_success.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return redact_text(
        "SyllaSync missed a scheduled run.\n"
        f"Last success: {stamp} ({elapsed_hours:.1f} hours ago, more than 26).\n"
        "Fix: Run python main.py --all, then python main.py --status.",
        limit=1500,
    )


def load_alert_state() -> dict:
    path = alert_state_path()
    if not path.is_file():
        return {"open": False, "alerted": False, "reason": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"open": False, "alerted": False, "reason": ""}
    if not isinstance(data, dict):
        return {"open": False, "alerted": False, "reason": ""}
    return {
        "open": bool(data.get("open")),
        "alerted": bool(data.get("alerted")),
        "reason": str(data.get("reason") or ""),
    }


def save_alert_state(state: dict) -> None:
    path = alert_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "open": bool(state.get("open")),
        "alerted": bool(state.get("alerted")),
        "reason": str(state.get("reason") or ""),
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def clear_alert_streak() -> None:
    save_alert_state({"open": False, "alerted": False, "reason": ""})


def post_discord(message: str) -> None:
    """POST a short message. Raises on failure. Never logs the webhook URL."""
    import requests

    from .config import DISCORD_WEBHOOK_URL

    response = requests.post(
        DISCORD_WEBHOOK_URL,
        json={"content": message[:1900]},
        timeout=15,
    )
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        status = getattr(response, "status_code", None)
        raise ValueError(
            f"Discord alert failed (HTTP {status or 'error'}). "
            f"{redact_text(exc)} The webhook URL was not logged."
        ) from exc


def desktop_notify(title: str, message: str) -> bool:
    """Best-effort desktop notification. Failure is ignored."""
    text = redact_text(message, limit=300).replace("\n", " ")
    try:
        if sys.platform == "darwin":
            safe = text.replace("\\", "\\\\").replace('"', '\\"')
            script = f'display notification "{safe}" with title "{title}"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=5)
            return True
        if sys.platform.startswith("linux"):
            subprocess.run(["notify-send", title, text], check=False, timeout=5)
            return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    return False


def write_alert_log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    flat = redact_text(message, limit=1500).replace("\n", " | ")
    append_line(alert_log_path(), f"{stamp} {flat}")


def deliver(message: str) -> str:
    """Send via Discord when configured, otherwise log and notify locally."""
    message = redact_text(message, limit=1500)
    if discord_alert_configured():
        try:
            post_discord(message)
            print("SyllaSync alert sent to Discord.")
            logger.info("SyllaSync alert sent to Discord.")
            return "discord"
        except Exception as exc:  # noqa: BLE001 — fall back so the alert is not lost
            logger.warning("Discord alert failed: %s", redact_text(exc))
    try:
        write_alert_log(message)
    except OSError as exc:
        logger.error("Could not write the alert log: %s", redact_text(exc))
    desktop_notify("SyllaSync", message)
    print(message, file=sys.stderr)
    return "local"


def maybe_alert(reason: str, message: str) -> bool:
    """Send at most one alert until a successful run clears the streak."""
    state = load_alert_state()
    if state.get("open") and state.get("alerted"):
        return False
    deliver(message)
    save_alert_state({"open": True, "alerted": True, "reason": reason})
    return True


def consider_status_alert(runs: list[dict], now: datetime) -> bool:
    """Alert for a failed last run, or a missed run when the last run succeeded."""
    if not runs:
        return False
    last = runs[-1]
    success = last_success_time(runs)
    if last.get("status") != "success":
        return maybe_alert(
            "failed",
            failure_message(last, missed_before=missed_run(success, now)),
        )
    if success is not None and missed_run(success, now):
        return maybe_alert("missed", missed_message(success, now))
    return False
