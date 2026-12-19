# FAQ

## What Canvas URL should I use?

`CANVAS_URL` is your school's Canvas address, for example `https://canvas.your-school.edu` or `https://your-school.instructure.com`. SyllaSync is not tied to one campus.

## Where do I create a Canvas token?

In Canvas, open **Account → Settings → New Access Token**. Copy the token once and put it in `.env` as `CANVAS_TOKEN`. Do not paste the token into a chat, issue, or email.

## What is `GOOGLE_SHEET_ID`?

It is the id of your copy of the tracker, not the template file in this repo. Copy `examples/syllasync-sheet-template.xlsx` into Google Sheets, then take the id from the URL.

## How do timezones work?

Leave `LOCAL_TIMEZONE` unset to use this computer's timezone. On Windows, setup maps the Windows time zone id to an IANA name. Set an IANA name such as `America/Chicago` only when you want a different zone. `--setup` shows the detected zone as the default.

## How do I skip Gemini?

Leave `GEMINI_API_KEY` unset. Local parsers still run.

## How do I skip Calendar or Discord?

Leave `GOOGLE_CALENDAR_ID` or `DISCORD_WEBHOOK_URL` blank. You can also set `SYNC_CALENDAR=0` or `SYNC_DISCORD=0` when a value is present.

## Why did the daily job do nothing?

A local schedule runs only while this computer is on and able to start the job. Sleep, shutdown, or a signed-out session skips that run. Use the GitHub Actions path in `docs/cloud-schedule.md` if the PC should not have to stay on.

## Does `--doctor` change anything?

No. It reads Canvas, the Sheet, and optional Calendar or Discord. It does not write rows, create events, or post a digest.
