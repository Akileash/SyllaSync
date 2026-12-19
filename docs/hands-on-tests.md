# Hands-on tests

These checks used a temp copy of the repo, dry runs, and placeholder config. They did not use a live `.env`, Sheet, Calendar, Discord, or schedule.

| Check | Result | What happened |
| --- | --- | --- |
| `SYNC_GRADES=0` | Pass | The grade-skip unit test passed. A dry run with placeholder Canvas settings skipped Canvas and wrote nothing. |
| `--install-schedule --print-only` and `--daemon` | Pass | Print-only showed the cron line and systemd units and did not add a crontab line. A fake-clock daemon ran one tick. |
| `--setup` in a temp folder | Pass | Wrote `.env`, hid the test token, and did not create `credentials.json`. |
| Service-account credentials | Pass | A service-account JSON was classified as `service_account`. No `token.json` was created. |
| `STALE_YEAR_POLICY` | Pass | `warn` and `override` left `2025-11-10` unchanged. `shift` moved it to `2026-11-10`. |
| `SYLLABUS_OCR=1` | Pass | `pdf2image` and `pytesseract` were missing. The helper skipped OCR and did not call Gemini. |
| Sheet tab name | Pass | A missing tab message named the tab and the required columns, and did not crash. |

`--doctor` on the empty temp copy stopped at the offline check and exited 1. That is the expected result before credentials exist.
