# Troubleshooting

Do not paste tokens, webhook URLs, or `credentials.json` into a chat or ticket. `--check` and `--doctor` print setting names and status, not secret values.

## Canvas 401 or unauthorized

The token is missing, expired, or revoked. Create a new Canvas token and update `.env` or `local.env`. Then run `python main.py --doctor`.

## Canvas 403 or forbidden

The token may belong to a different account, or `CANVAS_URL` may not be your school's Canvas host.

## Sheet or Calendar permission denied

For a service account, share the Sheet as Editor and the calendar with **Make changes to events**, using `client_email` from `credentials.json`. For OAuth, sign in with an account that can edit the Sheet. If the OAuth app is in testing, add that account as a test user.

## Missing Masterlist tab

Copy `examples/syllasync-sheet-template.xlsx` into Google Sheets, or add a tab named `Masterlist` with data starting at row 11. A simple sheet can set `SHEET_TAB_NAME` and `SHEET_DATA_START_ROW=2`.

## Placeholder `.env` values

`--check` fails when a required value still looks like `your_canvas_api_token` or `your_google_sheet_id`. Run `python main.py --setup` and replace those values.

## tzdata warning

This appears only when the active timezone is `America/Edmonton` or `Canada/Mountain` and the installed tzdata is older than 2026.5. Run `pip install -r requirements.txt` so tzdata 2026.5 is installed.

## Backup failed, write skipped

A live Sheet write stops if the backup tab cannot be created. Fix Sheet permissions, then re-run. Set `SHEET_BACKUP=0` only if you do not want backup tabs. Restore by copying the `SyllaSync_Backup_...` tab back over `Masterlist`, or by renaming the backup tab.

## Daily job did not run

Confirm the computer was on. On Windows, open Task Scheduler and look for `SyllaSync Daily`. On macOS, check `~/Library/LaunchAgents/com.syllasync.daily.plist`. On Linux, run `systemctl --user status syllasync.timer` or `crontab -l`. Logs are in `logs/daily_sync.log`.
