FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 oracle \
    && useradd --uid 10001 --gid oracle --no-create-home --home-dir /app oracle \
    && install -d -m 0750 -o oracle -g oracle /data

COPY calendar_export.py codeforces.py contests.py main.py storage.py ./
USER oracle:oracle
CMD ["python", "main.py"]
