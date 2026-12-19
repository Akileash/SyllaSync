# Google Cloud setup

SyllaSync needs a Google credential file named `credentials.json` in the project folder. Use either a service account or a Desktop OAuth client. Do not commit that file.

## 1. Create a project

1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Create a project, or pick an existing one.
3. Open **APIs & Services → Library**.
4. Enable **Google Sheets API**.
5. Enable **Google Calendar API** only if you want Calendar sync.

## 2a. Service account

1. Open **APIs & Services → Credentials → Create credentials → Service account**.
2. Create the account. A role is not required for Sheets access.
3. Open the account, then **Keys → Add key → JSON**.
4. Save the download as `credentials.json` in the SyllaSync folder.
5. Open the JSON and copy `client_email`. Share the Sheet with that address as **Editor**.
6. If you use Calendar, share the calendar with the same address and choose **Make changes to events**.

The example shape is in `examples/credentials.json.example`. Replace every placeholder. SyllaSync never writes this file.

## 2b. Desktop OAuth client

1. Configure the OAuth consent screen. If the app is in testing, add your Google account as a test user.
2. Create credentials: **OAuth client ID → Desktop app**.
3. Download the JSON and save it as `credentials.json`.
4. The first Sheets or Calendar run opens a browser and stores `token.json`. You do not share the Sheet with a service account.

The example shape is in `examples/credentials.oauth.json.example`.

## 3. Sheet id

Open your copy of the tracker. The id is the long value between `/d/` and `/edit` in the URL. Put it in `GOOGLE_SHEET_ID`. Do not paste the whole URL unless you are copying only that id.

## What setup checks

`python main.py --setup` writes `.env` and does not print secrets. `python main.py --doctor` then tries to open Canvas and the Sheet. It does not write to the Sheet, Calendar, or Discord.
