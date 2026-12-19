# Daily sync without leaving a PC on

Local Task Scheduler, launchd, systemd, cron, and `--daemon` still work. Those jobs run only while that computer is on.

To run `main.py --all` on GitHub's schedule instead:

1. Use a **private** copy of this repository. A public fork would expose workflow logs more widely. Assignment titles, due dates, and grades (if enabled) are processed on GitHub's runners.
2. Open **Settings → Secrets and variables → Actions** and add:
   - `CANVAS_URL`
   - `CANVAS_TOKEN`
   - `GOOGLE_SHEET_ID`
   - `GOOGLE_CREDENTIALS_JSON` (the full contents of `credentials.json`)
   - Optional: `GOOGLE_CALENDAR_ID`, `DISCORD_WEBHOOK_URL`, `LOCAL_TIMEZONE`, `SYNC_CALENDAR`, `SYNC_DISCORD`, `SYNC_GRADES`
3. Open `.github/workflows/daily-sync.yml` and uncomment the `schedule` block.
4. Run the workflow once from the Actions tab with **dry run** left on. That checks secrets and previews the sync without writing.
5. Turn the schedule off by commenting the `schedule` block again, or by disabling the workflow.

The workflow fails if a required secret is missing. It does not print secret values. Do not commit `.env` or `credentials.json`.
