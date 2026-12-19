# Run SyllaSync in Docker

Docker runs the same `main.py` commands without installing Python on the host. Config stays on the computer or server that owns the files. The image does not contain `.env`, `credentials.json`, or tokens.

## Build

```bash
docker build -t syllasync .
```

## First setup

Put these files in one folder on the host: `.env` (or run setup), `credentials.json`, and optionally `schedule.json` and `syllabi/`.

```bash
docker run --rm -it -v "$PWD:/data" syllasync --setup
docker run --rm -v "$PWD:/data" syllasync --doctor
docker run --rm -v "$PWD:/data" syllasync --all --dry-run
```

On Windows PowerShell, use `${PWD}` in place of `$PWD`.

`CANVAS_URL` is your school's Canvas address. It can be an Instructure host or a campus Canvas host. The container does not assume one university.

## Daily run

Schedule the same `docker run` command with the host's scheduler, or keep using `python main.py` and Windows Task Scheduler. Both paths read the mounted or local config.

Do not copy secrets into the image, and do not commit the mounted files.
