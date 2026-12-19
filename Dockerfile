# SyllaSync runtime. Secrets stay on the host and are mounted at /data.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SYLLASYNC_HOME=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
COPY syllasync ./syllasync
COPY examples ./examples

WORKDIR /data
ENTRYPOINT ["python", "/app/main.py"]
CMD ["--help"]
