# SyllaSync

I got tired of tracking deadlines across Canvas and a pile of syllabi, so I wrote this to do it for me. SyllaSync pulls the assignments and PDFs onto a Google Sheet, puts the due dates on Calendar, and can post what's coming up to Discord. Way quicker than checking everything by hand. The name is just syllabus plus sync, nothing fancy.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
[![Tests](https://github.com/Akileash/SyllaSync/actions/workflows/pytest.yml/badge.svg)](https://github.com/Akileash/SyllaSync/actions/workflows/pytest.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

## Setup

Python 3.10+.

**Windows**

```powershell
py -3 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item examples\schedule.example.json schedule.json
```

**macOS / Linux**

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp examples/schedule.example.json schedule.json
```

Put Google credentials in `credentials.json` (gitignored). Two options:

- Service account: download a JSON key (`examples/credentials.json.example`). Share the Sheet (Editor) and Calendar (Make changes to events) with `client_email`.
- Installed-app OAuth: download a Desktop client secrets file (`examples/credentials.oauth.json.example`). The first Sheets or Calendar run opens a browser and stores a refresh token in `token.json` (also gitignored). If the OAuth client is in testing mode, add your Google account as a test user. You do not share the Sheet or Calendar with a service account.

Default sheet tab is `Masterlist`, with data from row 11 (columns A–H and K–M; I–J are left alone). Set `SHEET_TAB_NAME` and `SHEET_DATA_START_ROW` for a different tab or a simple header-plus-rows sheet (start row 2, headers in row 1). Optional companion tab: `SHEET_META_TAB_NAME` (default `SyllaSync_Meta`). Missing tabs are not created automatically. Notes: `docs/google-sheet-instructions/`.

Then run the setup wizard (writes `.env`, does not print secrets, does not change `credentials.json`). When it can open the sheet, it also patches known Grade Tracker and My Classes formula errors. That workbook lives in Google Sheets (copy link in `docs/google-sheet-instructions/`), not in this repo. Running setup again leaves cells that are already correct alone.

```
python main.py --setup
```

Or copy `examples/.env.example` to `.env` and edit it (UTF-8). Never commit real values.

Required for a live `--all`: `CANVAS_URL`, `CANVAS_TOKEN`, `GOOGLE_SHEET_ID`

Optional: `GOOGLE_CALENDAR_ID`, `DISCORD_WEBHOOK_URL`, `SYNC_CALENDAR`, `SYNC_DISCORD`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `ALLOWED_COURSES`, `LOCAL_TIMEZONE` (unset uses this computer's timezone), `TERM_YEAR`, `CANVAS_PAST_DUE_DAYS`, `EXCEL_FILE_PATH`, `SYNC_GRADES`, `STALE_YEAR_POLICY`, `SYLLABUS_OCR`, `SHEET_TAB_NAME`, `SHEET_DATA_START_ROW`, `SHEET_META_TAB_NAME`

`local.env` overrides `.env`. Fill sections in `schedule.json`. Scanned syllabi with no text layer are skipped and Gemini is not called on blank input. `SYLLABUS_OCR=1` can try Tesseract if `pdf2image` and `pytesseract` are installed; it is off by default and missing tools are skipped.

```
python main.py --check --all
```

Exits 1 when a required value is missing or still a placeholder. Calendar and Discord are optional: a missing value is a warning, and the run continues. No network calls, no secrets printed. `python main.py --check` only needs Canvas.

## Running

```powershell
python main.py --all --dry-run
python main.py --all
python main.py --status
```

`--all` writes the Google Sheet. It also updates Calendar and posts the Discord digest when those are configured. If `GOOGLE_CALENDAR_ID` or `DISCORD_WEBHOOK_URL` is missing, that step is skipped and logged, and the Sheet sync still finishes. `SYNC_CALENDAR=0` or `SYNC_DISCORD=0` turns that step off even when a value is set. `--dry-run` previews creates/updates/deletes and writes nothing.

`--status` prints the last few runs, the last successful run, and whether Canvas, the Sheet, Calendar, and Discord are configured. It does not call those services and does not print tokens or webhook URLs. The exit code is 1 when the last run failed.

Each live run appends one line to `logs/run_history.jsonl` (time, duration, items added, updated, and skipped, warnings, and errors). The file rotates and stays in `logs/`, which is gitignored. If a run fails, or the last success is more than 26 hours old, SyllaSync sends one short alert: a Discord message when Discord is configured, otherwise a line in `logs/alerts.log` and a desktop notification when the system has one. `--status` sends that alert too when it is still due. A streak of failures sends it once; the next success clears it.

## Privacy

`--all` sends assignment titles and due dates to your Google Sheet. Calendar gets those due dates when `GOOGLE_CALENDAR_ID` is set and `SYNC_CALENDAR` is not `0`. Canvas grades go in Sheet columns K-M unless you set `SYNC_GRADES=0` (default is on, so nothing changes if you leave it). If `DISCORD_WEBHOOK_URL` is set and `SYNC_DISCORD` is not `0`, the weekly digest posts upcoming course, title, due date, and priority to that webhook. If `GEMINI_API_KEY` is set, extracted syllabus text is sent to Gemini; leave it unset to parse locally.

Secrets stay in `.env`, `local.env`, `credentials.json`, and `token.json` on this machine. Those files are gitignored. `--check` and the logs print variable names only, never the values. You can set the same names as environment variables instead of putting them in a file (`.env` will not overwrite ones already set).

## Optional local JSON

Gitignored. Copy from `examples\` and edit.

### `due_overrides.json`

Pin a due time when Canvas or a syllabus is wrong. Match by course and title. `end` is optional. Canvas dues in a year before `TERM_YEAR` stay as-is and are warned (`STALE_YEAR_POLICY=warn`, the default). `override` still leaves them as-is and prints a one-line pin hint. `shift` coerces those dates onto the term year the same way syllabus dates are, unless a pin already exists.

```json
{
  "overrides": [
    {
      "course": "PHYS 100",
      "title": "Midterm Review Quiz",
      "due": "2026-12-01 17:00",
      "end": "2026-12-01 18:00"
    },
    {
      "course": "CHEM 101",
      "title": "Lab Report 2",
      "due": "2026-11-15 23:59"
    }
  ]
}
```

### `ignored_items.json`

Hide items by `task_id`:

```json
{
  "ignored": [
    { "task_id": "canvas_1001" },
    { "task_id": "syllabus_phys_100_attendance_check_in" }
  ]
}
```

## Scheduling

Daily `main.py --all` at 18:00, logged to `logs/daily_sync.log`. Calendar and Discord are skipped when they are not configured, so a Sheet-only setup still completes. A failed run, or a gap of more than 26 hours since the last success, sends the alert described above.

### Windows

Task Scheduler is the recommended option (task name `SyllaSync Daily`):

```powershell
python main.py --install-schedule --time 18:00
python main.py --uninstall-schedule
```

Use `--task-name` to change the task name.

### macOS and Linux

`python main.py --install-schedule --time 18:00` prints a cron line, plus a launchd plist (macOS) or a systemd user timer (Linux). It does not install anything. Example cron (edit the paths, then `crontab -e`):

```
0 18 * * * cd /path/to/SyllaSync && mkdir -p logs && ./venv/bin/python main.py --all >> logs/daily_sync.log 2>&1
```

On macOS, save the printed plist under `~/Library/LaunchAgents/` and `launchctl load` it. On Linux, save the printed unit and timer under `~/.config/systemd/user/` and run `systemctl --user enable --now syllasync.timer`.

Or leave a process running: `python main.py --daemon --time 18:00`.

## Reset local setup

```powershell
python main.py --reset
```

`--reset` lists what it will remove and asks before deleting anything. A blank answer cancels. After you confirm, it removes generated local files (`token.json`, `syllasync_daily.cmd`, local Excel exports, and `logs/`) and, on Windows, the Task Scheduler job this tool installed. macOS and Linux schedules are not installed by this tool, so nothing is removed from cron, launchd, or systemd.

`.env`, `local.env`, and `credentials.json` are listed separately and deleted only if you explicitly agree.

`--reset` does not change the Google Sheet, does not delete Calendar events, and does not call Discord. It does not print secret values. `schedule.json`, syllabus PDFs, and your override lists are left in place.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Akileash Saravanan.

## Community and privacy

- [Contributing](CONTRIBUTING.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Security](SECURITY.md)
- [Privacy](PRIVACY.md) — what is read, stored, and sent
- Setup questions: [Discussions Q&A](https://github.com/Akileash/SyllaSync/discussions/categories/q-a)

Do not put tokens, grades, or real syllabi in issues, pull requests, or discussions. Vulnerability reports go through [GitHub Security Advisories](https://github.com/Akileash/SyllaSync/security/advisories/new).
