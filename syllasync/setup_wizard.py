"""Interactive first-run setup: write .env from prompts.

Stdlib only, plus a credentials-type helper. Never prints secret values.
Does not write credentials.json. For a service-account key, shows
client_email so the user knows who to share with. For an OAuth client,
explains the browser sign-in and test-user requirement.
"""

from __future__ import annotations

import getpass
import json
import re
from collections.abc import Callable
from pathlib import Path

from .config import system_timezone_name
from .google_auth import AUTH_OAUTH, AUTH_SERVICE_ACCOUNT, credentials_kind

SECRET_KEYS = frozenset(
    {"CANVAS_TOKEN", "GEMINI_API_KEY", "DISCORD_WEBHOOK_URL"}
)
OPTIONAL_KEYS = frozenset(
    {
        "GOOGLE_CALENDAR_ID",
        "DISCORD_WEBHOOK_URL",
        "GEMINI_API_KEY",
        "TERM_YEAR",
        "GEMINI_MODEL",
    }
)
_EXAMPLE_MARKERS = (
    "your_",
    "your-",
    "your-university",
    "your_google_sheet",
    "your_email@",
    "your_gemini",
    "your_webhook",
    "your_canvas",
)
# Keys the wizard prompts for, in order.
FIELD_NAMES = (
    "CANVAS_URL",
    "CANVAS_TOKEN",
    "GOOGLE_SHEET_ID",
    "GOOGLE_CALENDAR_ID",
    "DISCORD_WEBHOOK_URL",
    "GEMINI_API_KEY",
    "LOCAL_TIMEZONE",
    "TERM_YEAR",
    "SYNC_GRADES",
    "SHEET_TAB_NAME",
    "SHEET_DATA_START_ROW",
)
_ASSIGN_RE = re.compile(r"^(\s*#\s*)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def is_secret(name: str) -> bool:
    return name in SECRET_KEYS


def is_example_value(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _EXAMPLE_MARKERS)


def parse_env(text: str) -> dict[str, str]:
    """Parse KEY=value lines. Comments and blank lines are skipped."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].strip()
        if "=" not in stripped:
            continue
        key, _, raw = stripped.partition("=")
        key = key.strip()
        if not key:
            continue
        values[key] = _unquote(raw.strip())
    return values


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        inner = value[1:-1]
        if value[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def format_env_value(value: str) -> str:
    if value == "":
        return ""
    if any(ch in value for ch in ' \t#\'"\\'):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def upsert_env(template: str, values: dict[str, str]) -> str:
    """Update KEY=value lines in *template*; append keys that were not present."""
    seen: set[str] = set()
    lines: list[str] = []
    for line in template.splitlines():
        match = _ASSIGN_RE.match(line)
        if not match:
            lines.append(line)
            continue
        key = match.group(2)
        if key not in values:
            lines.append(line)
            continue
        seen.add(key)
        lines.append(_assignment_line(key, values[key]))
    for key, value in values.items():
        if key in seen:
            continue
        if value == "" and key in OPTIONAL_KEYS:
            continue
        lines.append(_assignment_line(key, value))
    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    if not text:
        text = "\n".join(_assignment_line(k, v) for k, v in values.items() if v or k not in OPTIONAL_KEYS)
        if text:
            text += "\n"
    return text


def _assignment_line(key: str, value: str) -> str:
    if value == "" and key in OPTIONAL_KEYS:
        return f"# {key}="
    return f"{key}={format_env_value(value)}"


def read_client_email(credentials_path: Path) -> str | None:
    """Return the service-account client_email, or None. Never returns the key."""
    try:
        data = json.loads(credentials_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    email = str(data.get("client_email") or "").strip()
    return email or None


def load_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return parse_env(path.read_text(encoding="utf-8-sig"))


def _ask(prompt: str, input_fn: Callable[[str], str]) -> str:
    return input_fn(prompt).strip()


def _ask_yes_no(
    prompt: str,
    input_fn: Callable[[str], str],
    *,
    default: bool = True,
) -> bool:
    raw = _ask(prompt, input_fn).lower()
    if not raw:
        return default
    return raw in {"y", "yes"}


def _field_prompt(name: str, *, optional: bool) -> str:
    labels = {
        "CANVAS_URL": "Canvas base URL for your school (e.g. https://canvas.your-school.edu)",
        "CANVAS_TOKEN": "Canvas API token",
        "GOOGLE_SHEET_ID": "Google Sheet ID",
        "GOOGLE_CALENDAR_ID": "Google Calendar ID (email or calendar ID, not an iCal URL)",
        "DISCORD_WEBHOOK_URL": "Discord webhook URL",
        "GEMINI_API_KEY": "Gemini API key",
        "LOCAL_TIMEZONE": "Local timezone (IANA, e.g. America/Chicago)",
        "TERM_YEAR": "Term year (Fall start year)",
        "SYNC_GRADES": "Pull Canvas grades into the sheet?",
        "SHEET_TAB_NAME": "Sheet tab name",
        "SHEET_DATA_START_ROW": "Sheet data start row (1-based)",
    }
    label = labels.get(name, name)
    if name == "SYNC_GRADES":
        return f"{label} [Y/n]: "
    if name == "TERM_YEAR":
        return f"{label}, blank to infer: "
    if name == "LOCAL_TIMEZONE":
        detected = system_timezone_name()
        if detected:
            return f"{label} [{detected}]: "
        return f"{label} (required): "
    if name == "SHEET_TAB_NAME":
        return f"{label} [Masterlist]: "
    if name == "SHEET_DATA_START_ROW":
        return f"{label} [11]: "
    if optional:
        return f"{label} (optional, blank to skip): "
    return f"{label}: "


def collect_values(
    existing: dict[str, str],
    *,
    input_fn: Callable[[str], str],
    secret_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> dict[str, str]:
    """Prompt for each field. Secret values are never written to *print_fn*."""
    result = dict(existing)
    for name in FIELD_NAMES:
        optional = name in OPTIONAL_KEYS
        current = str(existing.get(name, "") or "").strip()
        if current:
            if is_secret(name):
                print_fn(f"{name} is already set (value hidden).")
            else:
                print_fn(f"{name} is currently {current}.")
            if _ask_yes_no(f"Keep {name}? [Y/n]: ", input_fn, default=True):
                result[name] = current
                continue
        if name == "SYNC_GRADES":
            yes = _ask_yes_no(_field_prompt(name, optional=False), input_fn, default=True)
            result[name] = "1" if yes else "0"
            continue
        prompt = _field_prompt(name, optional=optional)
        if is_secret(name):
            raw = secret_fn(prompt).strip()
        else:
            raw = _ask(prompt, input_fn)
        if not raw:
            if name == "LOCAL_TIMEZONE" and not current:
                detected = system_timezone_name()
                if detected:
                    result[name] = detected
                else:
                    while not raw:
                        print_fn(f"{name} is required.")
                        raw = _ask(prompt, input_fn)
                    result[name] = raw
            elif name == "SHEET_TAB_NAME" and not current:
                result[name] = "Masterlist"
            elif name == "SHEET_DATA_START_ROW" and not current:
                result[name] = "11"
            elif optional:
                result[name] = ""
            elif current:
                result[name] = current
            else:
                while not raw:
                    print_fn(f"{name} is required.")
                    if is_secret(name):
                        raw = secret_fn(prompt).strip()
                    else:
                        raw = _ask(prompt, input_fn)
                result[name] = raw
        else:
            if name == "SHEET_DATA_START_ROW":
                try:
                    number = int(raw)
                except ValueError:
                    number = 0
                if number < 1:
                    print_fn("SHEET_DATA_START_ROW must be a positive integer; using 11.")
                    result[name] = "11"
                else:
                    result[name] = str(number)
            else:
                result[name] = raw
    return result


def _example_file(repo: Path, name: str) -> Path | None:
    candidates = [
        repo / "examples" / name,
        Path(__file__).resolve().parent / "data" / name,
        Path(__file__).resolve().parent.parent / "examples" / name,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _copy_schedule_if_missing(repo: Path, print_fn: Callable[[str], None]) -> None:
    dest = repo / "schedule.json"
    src = _example_file(repo, "schedule.example.json")
    if dest.exists() or src is None:
        return
    dest.write_bytes(src.read_bytes())
    print_fn("Copied schedule.example.json to schedule.json.")


def run_setup(
    repo_dir: str | Path,
    *,
    input_fn: Callable[[str], str] | None = None,
    secret_fn: Callable[[str], str] | None = None,
    print_fn: Callable[[str], None] | None = None,
) -> int:
    """Walk through .env prompts and write the file. Returns an exit code."""
    repo = Path(repo_dir)
    env_path = repo / ".env"
    example_path = repo / "examples" / ".env.example"
    creds_path = repo / "credentials.json"
    def _safe_input(prompt: str) -> str:
        try:
            return (input_fn or input)(prompt)
        except EOFError:
            out("Setup stopped because input ended. Nothing else was changed.")
            raise

    def _safe_secret(prompt: str) -> str:
        try:
            return (secret_fn or getpass.getpass)(prompt)
        except EOFError:
            out("Setup stopped because input ended. Nothing else was changed.")
            raise

    ask = _safe_input
    secret = _safe_secret
    out = print_fn or (lambda msg: print(msg))

    out("SyllaSync setup. Answers go into .env only.")
    out("credentials.json is not changed. Secret values are not printed.")
    out("Prerequisites: Python 3.10+, a Canvas API token, and a Google Sheet.")
    out(
        "Enable the Google Sheets API, and the Calendar API if you want Calendar. "
        "Put a service-account key or Desktop OAuth client in credentials.json. "
        "Walkthrough: docs/google-cloud.md"
    )
    out(
        "Copy examples/syllasync-sheet-template.xlsx into Google Sheets "
        "(File, Import, or upload and Open with Google Sheets), then paste that Sheet id."
    )
    out(
        "Google Calendar and Discord are optional. Leave them blank to sync "
        "the Sheet only. Set SYNC_CALENDAR=0 or SYNC_DISCORD=0 to turn either "
        "one off even when its value is set."
    )

    if env_path.is_file():
        template = env_path.read_text(encoding="utf-8-sig")
        existing = parse_env(template)
        out(".env already exists. You can keep or replace each value.")
    else:
        template = (
            example_path.read_text(encoding="utf-8-sig") if example_path.is_file() else ""
        )
        existing = parse_env(template)
        # Example placeholders should not be treated as real saved values.
        existing = {
            key: value
            for key, value in existing.items()
            if value and not is_example_value(value)
        }

    try:
        values = collect_values(
            existing, input_fn=ask, secret_fn=secret, print_fn=out
        )
    except EOFError:
        return 1
    text = upsert_env(template, values)
    env_path.write_text(text, encoding="utf-8", newline="\n")
    out("Wrote .env. Secret values were not printed.")

    _copy_schedule_if_missing(repo, out)

    out(_credentials_hint(creds_path))
    out(
        "Sheet layout defaults to tab Masterlist, data from row 11, columns "
        "A-H and K-M (I-J are left alone). Set SHEET_TAB_NAME and "
        "SHEET_DATA_START_ROW for a different tab or a simple header-plus-rows "
        "sheet (SHEET_DATA_START_ROW=2, headers in row 1). Missing tabs are "
        "not created automatically."
    )

    from .sheet_template_patch import patch_user_sheet

    out(patch_user_sheet(repo / "credentials.json", values.get("GOOGLE_SHEET_ID", "")))
    _offer_course_pick(values, env_path, template, ask, out)
    _offer_class_setup(repo, values, ask, out)
    _offer_schedule(ask, out)

    out("Next: python main.py --doctor")
    out("Then preview with: python main.py --all --dry-run")
    return 0


def _offer_course_pick(values, env_path, template, ask, out) -> None:
    if not _ask_yes_no("Look up your active Canvas courses and choose which to sync? [y/N]: ", ask, default=False):
        return
    try:
        from .canvas_module import list_active_course_labels

        labels = list_active_course_labels()
    except Exception:
        out("Could not list Canvas courses. ALLOWED_COURSES was left unchanged. The token was not printed.")
        return
    if not labels:
        out("Canvas returned no active courses.")
        return
    out("Active courses:")
    for index, label in enumerate(labels, start=1):
        out(f"  {index}. {label}")
    raw = _ask("Numbers to sync, comma-separated, or blank for all: ", ask)
    if not raw:
        values["ALLOWED_COURSES"] = ""
    else:
        chosen: list[str] = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit() and 1 <= int(part) <= len(labels):
                chosen.append(labels[int(part) - 1])
        values["ALLOWED_COURSES"] = ",".join(chosen)
    text = upsert_env(env_path.read_text(encoding="utf-8-sig"), {"ALLOWED_COURSES": values.get("ALLOWED_COURSES", "")})
    env_path.write_text(text, encoding="utf-8", newline="\n")
    out("Updated ALLOWED_COURSES in .env.")


def _offer_class_setup(repo, values, ask, out) -> None:
    if not _ask_yes_no("Fill empty class-setup cells on the Sheet now? [y/N]: ", ask, default=False):
        return
    sheet_id = str(values.get("GOOGLE_SHEET_ID") or "").strip()
    creds = repo / "credentials.json"
    if not sheet_id or not creds.is_file():
        out("Class setup skipped (Sheet id or credentials.json is missing).")
        return
    try:
        from .class_setup import apply_class_setup
        from .sheet_template_patch import _open_spreadsheet

        spreadsheet = _open_spreadsheet(creds, sheet_id)
        out(apply_class_setup(spreadsheet))
    except Exception:
        out("Class setup skipped (could not update the spreadsheet).")


def _offer_schedule(ask, out) -> None:
    if not _ask_yes_no("Install the daily schedule now? [y/N]: ", ask, default=False):
        out("Daily schedule skipped. You can run python main.py --install-schedule later.")
        return
    from .schedule_installer import install_schedule

    install_schedule(confirm_fn=lambda _prompt: "y")



def _credentials_hint(creds_path: Path) -> str:
    """Describe which credentials.json type was found. Never prints secrets."""
    if not creds_path.is_file():
        return (
            "Put credentials.json in the project folder: a service-account key "
            "(examples/credentials.json.example) or a Desktop OAuth client secrets "
            "file (examples/credentials.oauth.json.example). This wizard does not "
            "write credentials.json. For a service account, share the Sheet (Editor) "
            "and Calendar (Make changes to events) with its client_email. For OAuth, "
            "the first Sheets or Calendar run opens a browser; if the client is in "
            "testing mode, add your Google account as a test user."
        )
    try:
        data = json.loads(creds_path.read_text(encoding="utf-8-sig"))
        kind = credentials_kind(data)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return (
            "credentials.json is present but could not be read. It is not changed. "
            "Use a service-account key or a Desktop OAuth client secrets file."
        )
    if kind == AUTH_SERVICE_ACCOUNT:
        email = read_client_email(creds_path)
        if email:
            return (
                "Share the Sheet (Editor) and Calendar (Make changes to events) "
                f"with {email}."
            )
        return (
            "credentials.json is a service-account key, but no client_email was "
            "found. Share the Sheet and Calendar with the service account email."
        )
    if kind == AUTH_OAUTH:
        return (
            "credentials.json is an OAuth client. The first Sheets or Calendar "
            "run will open a browser and save token.json. If the client is in "
            "testing mode, add your Google account as a test user. You do not "
            "need to share the Sheet or Calendar with a service account."
        )
    return (
        "credentials.json is present, but it is not a service-account key or "
        "an installed-app / web OAuth client. See "
        "examples/credentials.json.example or examples/credentials.oauth.json.example."
    )


def main() -> None:
    repo = Path(__file__).resolve().parent.parent
    raise SystemExit(run_setup(repo))


if __name__ == "__main__":
    main()
