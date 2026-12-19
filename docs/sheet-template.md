# Sheet template

New users need their own copy of the tracker. The blank workbook is `examples/syllasync-sheet-template.xlsx`.

1. Upload that file to Google Drive.
2. Open it with Google Sheets.
3. Keep your copy. Do not put grades or tokens in a shared public Sheet.
4. Copy the Sheet id from the URL into `GOOGLE_SHEET_ID`.

The workbook includes:

- `Masterlist` — data starts at row 11. Columns A–H and K–M are the sync columns. I–J are left alone.
- `SyllaSync_Meta` — task ids used to match rows across machines.
- `Programming`, `My Classes`, and `Grade Tracker` — class setup and the formula fixes from the template patch.

A service account needs Editor access on your copy. OAuth uses the Google account you sign in with, so that extra share is not required.

There is no public "Make a copy" Google link in this repository yet. The committed workbook is the template you copy.
