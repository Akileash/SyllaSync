# Security policy

## Supported versions

Security fixes land on the `main` branch. There is no separate long-term
release line. The application does not phone home for updates.

| Version | Supported |
| --- | --- |
| `main` | Yes |

## Reporting a vulnerability

Report privately with a [GitHub Security Advisory](https://github.com/Akileash/SyllaSync/security/advisories/new).

Use that form for token handling, credential storage, data sent to the wrong
place, and anything else that would put a student's account or coursework at
risk. Do not open a public issue, discussion, or pull request for a
vulnerability.

There is no public project email. The advisory is the private path.

## What not to include

Do not post any of the following in a public issue, pull request, discussion,
or commit, including inside a screenshot or a log:

- Canvas tokens, Gemini API keys, Discord webhook URLs
- `credentials.json`, `token.json`, `token.pickle`, `.env`, or `local.env`
- OAuth client secrets or service-account private keys
- Grades, points, or real syllabi

`python main.py --check` prints setting names only. Paste that if a maintainer
needs to see which settings are missing. It does not call Canvas, Google,
Gemini, or Discord.

If a log line might contain a secret, delete the value before you send it.
The app redacts tokens, webhook URLs, and keys from error text it prints, but
a traceback from another tool might not.

## What happens next

The maintainer will acknowledge the advisory, confirm whether it reproduces,
and agree on a fix before any public write-up. Please give a reasonable window
to ship a fix before discussing the details in public.
