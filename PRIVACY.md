# Privacy

SyllaSync runs on your computer. It does not send telemetry or usage analytics, and it does not contact the project author. Canvas, Google, Discord, and Gemini are called only when you configured that service and ran a command that uses it. Assignment titles and due dates go only to the destinations you enabled.

This file describes the current program. It was checked against the source, not against a planned design. If a change sends new data off the machine, or stops sending something this file describes, that change updates this file in the same pull request.

There is no documentation website. The `docs/` folder is files in this repository. Do not add an analytics snippet to those files, or to a future docs site, unless the snippet is off by default and this file describes it in that same change.

## Outbound services

| Service | Called when | How to turn it off |
| --- | --- | --- |
| Your Canvas host (`CANVAS_URL`) | A normal run has `CANVAS_URL` and `CANVAS_TOKEN` set | Unset both, or run `python main.py --syllabus-only` (local PDFs only). `CANVAS_READ_ANNOUNCEMENTS=0` skips announcements. `--skip-canvas-download` skips syllabus PDF downloads and still reads assignments |
| Google Sheets API | `--google` or `--all`, and `GOOGLE_SHEET_ID` plus `credentials.json` are set | Leave off `--google` / `--all`, or unset `GOOGLE_SHEET_ID`. `--setup` can also patch formulas and fill empty class-setup cells; skip setup, or run it before `credentials.json` exists. A live write first copies the data tab to a backup tab unless `SHEET_BACKUP=0` |
| Google Calendar API | `--calendar` or `--all`, `GOOGLE_CALENDAR_ID` is set, and `SYNC_CALENDAR` is not `0` | `SYNC_CALENDAR=0`, unset `GOOGLE_CALENDAR_ID`, or do not pass `--calendar` |
| Google OAuth / token endpoint | A Sheets or Calendar call uses `credentials.json` | Do not run Sheets, Calendar, or the setup formula patch. Delete `token.json` with `--reset` if you want the saved OAuth token gone |
| Discord webhook | `--weekly` or `--all`, `DISCORD_WEBHOOK_URL` is a webhook URL, and `SYNC_DISCORD` is not `0` | `SYNC_DISCORD=0`, unset `DISCORD_WEBHOOK_URL`, or do not pass `--weekly` |
| Gemini API | `GEMINI_API_KEY` is set, a PDF in `syllabi/` has usable text, and the local parsers found no rows in that file | Unset `GEMINI_API_KEY`. Scanned PDFs with no text layer are not sent |
| GitHub Releases | Not called. The app has no update check | Nothing to disable. A future check may contact only GitHub Releases, must send no course, grade, token, or identity data, must have an off switch, and must update this file in the same pull request |

`python main.py --check` does not call any of these. It prints setting names, never values.

`python main.py --doctor` runs `--check`, then read-only calls to Canvas, the Sheet, and Calendar or Discord when those are configured. It does not write rows, create events, or post to Discord.

The optional GitHub Actions workflow in `.github/workflows/daily-sync.yml` runs the same sync on GitHub's runners when you enable it in your own copy. Secrets stay in GitHub Actions secrets. Prefer a private repository.

`python main.py --reset` does not call any of these. It does not change the Sheet, Calendar, or Discord.

`python main.py --all --dry-run` still reads Canvas, and it reads the Sheet and Calendar when those steps are configured, so it can print a preview. It can call Gemini under the rules above. It does not create, update, or delete Sheet cells or Calendar events, and it does not post to Discord.

## What is read

### Canvas

The token in `CANVAS_TOKEN` is sent only to the host in `CANVAS_URL`, as a bearer token. Canvas is read-only: SyllaSync does not submit work, post grades, or edit courses.

On a normal run it requests:

- Your active courses. `ALLOWED_COURSES` and `schedule.json` then drop courses that do not match. The course-list request itself still happens.
- Published assignments in the courses that remain: id, title, and due date. The lookback window is `CANVAS_PAST_DUE_DAYS` (default 21) plus anything pinned in `due_overrides.json`.
- The current user's submission (score, grade text, points possible, workflow state, submitted time, graded time) only when `SYNC_GRADES` is on. `SYNC_GRADES=0` lists assignments without `include=submission`, and those grade fields are not copied into the tracker.
- Announcements, unless `CANVAS_READ_ANNOUNCEMENTS=0`. The HTML is parsed on your machine for an exam name and a date. That sentence is not a Sheet, Calendar, or Discord field.
- Syllabus and schedule PDFs whose titles match syllabus, weekly schedule, course outline, or a similar name, from course modules, course files, and PDF links on the syllabus page. Files are saved under `syllabi/`.

The fields copied into the tracker are course code or name, assignment id, title, due date, a source label, and, when grades are on, points earned, points possible, grade text, and a Submitted status when Canvas shows a turn-in or a grade. SyllaSync does not copy your Canvas profile name, email, or student id into the Sheet, Calendar, Discord, or the local workbook.

### Syllabus files and Gemini

PDFs in `syllabi/` are read locally (PyPDF2, and pypdfium2 if it is installed). `SYLLABUS_OCR=1` can run Tesseract on this machine. OCR is off by default and does not call a network service by itself.

Gemini is a fallback. It runs only when `GEMINI_API_KEY` is set, the extracted text has enough letters to be usable, and the built-in parsers found no rows. The request is the parser instruction, the term year, and the first 30,000 characters of that text. The PDF file is not uploaded. Grades, the Canvas token, and the Discord webhook are not included. The model name is `GEMINI_MODEL`, or `gemini-3.6-flash` if you leave it unset. The reply is parsed locally into course, title, and due date.

If the key is unset, or the local parsers already returned rows, Gemini is not called.

### Google

`credentials.json` is either a service-account key or a Desktop OAuth client secrets file. Both are gitignored. The app does not write that file.

Service-account calls use the key to ask Google for an access token, then call the API. OAuth calls open a browser once, listen on localhost for the redirect (`port=0`, so the port is chosen on your machine), and save the result in `token.json`. Later runs reuse that file and refresh it against the token URL in the client file (normally `https://oauth2.googleapis.com/token`). The refresh sends the refresh token, not your courses. A service-account setup does not create `token.json`.

Sheets scope requested: `https://www.googleapis.com/auth/spreadsheets`. The Drive scope is not requested.

Calendar scopes requested: `https://www.googleapis.com/auth/calendar.events` and `https://www.googleapis.com/auth/calendar`. OAuth asks for the Sheets scope and both Calendar scopes together so one `token.json` covers both APIs.

A live Sheet sync reads the data tab (default `Masterlist`) and writes columns A–H and K–M. Columns I and J are not written. The data tab is not created if it is missing. Before that write, SyllaSync copies the data tab to a timestamped backup tab in the same spreadsheet unless `SHEET_BACKUP=0`. Backup tabs stay in your Drive. A companion tab (default `SyllaSync_Meta`) is created if it is missing, and it stores task id, course, title, and due date. `--setup` may also read and rewrite specific formula cells on the Grade Tracker and My Classes tabs, and may fill empty Programming and My Classes cells from `schedule.json` and syllabus text. It does not print those cells.

A Calendar sync lists events from 120 days ago through 730 days ahead so it can find events it created. Google returns that window to the program on your machine. Only events marked as Sylla Sync (the description cites Sylla Sync, or a private property is set) are created, updated, or deleted. Other events are not copied to the Sheet, Discord, or Gemini.

### Discord

The weekly digest is an embed posted to `DISCORD_WEBHOOK_URL`. It includes a title, the count of items due in the next 7 days, your `LOCAL_TIMEZONE` name (or the computer's zone), and one line per item: course, title, due date, and a priority tag when priority is High or Critical. Finished items (complete, graded, submitted, cancelled) are left out. Grades, scores, syllabus text, and your name are not in the embed. The webhook URL is not printed.

### What is not sent anywhere

- Grades, except as described in the next section
- Syllabus prose, except the Gemini fallback above
- Announcement HTML, beyond the exam title and date extracted locally
- The contents of `.env`, `local.env`, `credentials.json`, or `token.json`
- `schedule.json`, `due_overrides.json`, and `ignored_items.json` (they only filter or adjust dates on your machine)

## Grades

`SYNC_GRADES` defaults to on.

When it is on, scores are read from Canvas for the current user and written to Google Sheet columns K–M (points earned, points possible, grade) during `--google` or `--all`. The same values can sit in the local workbook (`assignments.xlsx`) when you are not pushing to Google. They are not put on Calendar events and they are not posted to Discord or Gemini.

When `SYNC_GRADES=0`, Canvas is asked for assignments without submission data. Columns K–M are not refreshed from Canvas. A Sheet rewrite can copy the values already in those cells back onto the same Sheet. Those existing cells are not forwarded to Calendar, Discord, or Gemini.

## Local files

These stay on the computer. The secret ones are gitignored.

| File | What it holds |
| --- | --- |
| `.env`, `local.env` | Your settings, including `CANVAS_TOKEN`, `GEMINI_API_KEY`, `DISCORD_WEBHOOK_URL`, and the Google ids. `local.env` overrides `.env`. A variable already set in the environment is not overwritten by `.env` |
| `credentials.json` | Service-account private key, or OAuth client id and secret |
| `token.json` | OAuth access token and refresh token, written by the Google auth library. Not created for a service account |
| `token.pickle` | Not written by the current code. `--reset` still deletes it if an older run left it behind |
| `schedule.json` | Your section list, used to filter Canvas courses |
| `due_overrides.json`, `ignored_items.json` | Due-date pins and hidden task ids |
| `syllabi/` | PDFs downloaded from Canvas or placed there by you |
| `.syllasync_task_state.json` | Local task ids, aliases, and saved status, priority, and estimated time |
| `assignments.xlsx` | Local tracker: course, title, due date, estimated time, status, priority, task id, draft flag, and the grade columns when grades were fetched |
| `Sylla_Sync_Dashboard.xlsx` | Local dashboard built from the workbook: course, title, due date, estimated time, status, and priority |
| `logs/` | Local run logs. Course names can appear. Error text is redacted for tokens, webhook URLs, and keys. Logs are not uploaded |
| `syllasync_daily.cmd` | Windows scheduled-task wrapper, if install needed one |

`--reset` deletes the generated local files after you confirm, and deletes `.env`, `local.env`, and `credentials.json` only if you confirm a second time. It leaves `schedule.json`, syllabus PDFs, and the override lists in place.

## Where titles and due dates go

After a run, course, title, and due date can be written to:

- The Google Sheet when you used `--google` or `--all`. Columns A–H are task id, status, due date, due date again (for the sheet formula), due time, course, a type guessed from the title, and title. The meta tab gets task id, course, title, and due date
- The local Excel files when you did not use `--google`
- Google Calendar, as an event summary (`course - title`), start and end, a description with task id, priority, status, and estimated time, a one-day popup reminder, and private properties for matching. No attendees are added. This happens only when Calendar is enabled as in the table above
- Discord, in the weekly digest, only when Discord is enabled as in the table above

They are not sent to a service you left unset or switched off.

## Update checks and a local web UI

The program does not check for updates and does not contact GitHub Releases. GitHub Actions runs `pytest` on the public source when someone pushes to this repository. That workflow does not receive your `.env` or course files.

There is no local web UI. The only localhost listener is the short-lived OAuth redirect during Google sign-in. It binds to localhost, not a public address, and it exits when sign-in finishes.

If an update check is added, it sends no course or identity data. If a local web UI is added, it listens on localhost only unless you opt in. Either change updates this file in the same pull request, including how to turn the feature off.

## Other people's policies

Once data reaches Canvas, Google, Discord, or Gemini, that service's own policy applies. SyllaSync does not run those services.
