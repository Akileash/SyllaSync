# v1 evaluation

Evaluation of the six items in the v1 improvement list. Sizes are S, M, or L.

## 1. Gemini 429/503 errors

**Verdict:** skip for v1. **Size:** S.

`_gemini_generate` already uses `with_retries`, and `retry_utils` retries 429 and 503. Local parsers run first. A live count of lost ENGG 299 or MATH 209 dates was not repeated here, because that would need the owner's syllabus files and Gemini key.

## 2. Calendar dry-run update count

**Verdict:** do. **Size:** S.

Dry-run printed `update` but incremented `updated` only on a live write. The dry-run branch now increments the same counter. This was a count bug, not a missed Calendar write.

## 3. GitHub Actions CI and README badge

**Verdict:** already done. **Size:** S.

`.github/workflows/pytest.yml` runs pytest on Python 3.10 with no secrets. The README already has the Tests badge. No Windows-only test failed the Linux suite in this run.

## 4. pip package and v1.0 tag

**Verdict:** do the package now; tag later. **Size:** M for packaging.

`pyproject.toml` adds the `syllasync` command. `python main.py` still works from a clone, so existing Task Scheduler jobs keep working. The `v1.0.0` tag is left for the owner after this pull request is merged.

## 5. README demo GIF or screenshots

**Verdict:** later. **Size:** S.

A GIF would need sample data only. No screenshots or GIF were added, because none were captured from a fake Sheet.

## 6. Fresh install as a classmate

**Verdict:** do. **Size:** M.

A temp copy with no `.env` or `credentials.json` failed `--check` and `--doctor` with setting names only. `--setup` now points at the Sheet template and the Google Cloud walkthrough. A first live sync still needs the student's own Canvas token, Google credential file, and Sheet copy. Those steps are in the README and docs. The 10-minute path was not timed against live Canvas or Google in this run.
