# Contributing to SyllaSync

Thanks for looking at the project. SyllaSync is a local command-line tool that reads Canvas and syllabus files on your machine and, only when you turn them on, writes to your Google Sheet, Google Calendar, and Discord.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Secrets, grades, and real syllabi

Do not commit, paste, or attach any of the following in a pull request, issue, discussion, or log snippet:

- `.env`, `local.env`, `credentials.json`, `token.json`, or `token.pickle`
- Canvas tokens, Gemini keys, Discord webhook URLs, Google sheet or calendar IDs that are yours, OAuth client secrets, or service-account private keys
- Grades, points, or submission scores
- Real syllabi, real course PDFs, or a real `schedule.json`

`python main.py --check` prints variable names only. That output is safe to share. Replace any other command output that contains a course you do not want public.

Use the placeholders in `examples/`. The tests do not need live credentials.

Report a vulnerability in private. See [SECURITY.md](SECURITY.md). Do not open a public issue for token handling.

Setup questions go in [GitHub Discussions (Q&A)](https://github.com/Akileash/SyllaSync/discussions/categories/q-a), not the issue tracker.

## Development setup

Python 3.10 or newer.

**Windows**

```powershell
py -3 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item examples\schedule.example.json schedule.json
Copy-Item examples\.env.example .env
```

**macOS / Linux**

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp examples/schedule.example.json schedule.json
cp examples/.env.example .env
```

Leave the example placeholders in `.env` unless you are running against your own accounts. `.env`, `local.env`, `credentials.json`, `token.json`, `schedule.json`, `syllabi/`, and the Excel exports are gitignored. Do not force-add them.

`python main.py --check` confirms the sample config without calling Canvas, Google, Gemini, or Discord.

## Tests

From the repository root, with the virtual environment active:

```bash
pytest
```

That is the same command [GitHub Actions](.github/workflows/pytest.yml) runs on Python 3.10. A pull request needs `pytest` green.

Optional lint (not run in CI):

```bash
ruff check
```

## Pull requests

1. Branch from `main`.
2. Keep the change focused.
3. Run `pytest`.
4. Open a pull request. The template asks you to confirm tests, that no secrets or real course data are included, and that docs are updated when behavior changes.
5. If the change sends any data off the machine, or stops sending data the [privacy policy](PRIVACY.md) describes, update `PRIVACY.md` in the same pull request.

Do not add analytics, telemetry, or a docs-site tracker. If a future docs site needs a snippet, it stays off by default and `PRIVACY.md` describes it in that same change.
