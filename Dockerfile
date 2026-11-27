# Pi Calendar in a container. See "Running with Docker" in README.md.
FROM python:3.12-slim

# cryptography: phone notifications and Face ID for the Private folder.
# pillow: picture thumbnails in Files. For video thumbnails too, add ffmpeg:
#   RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir cryptography pillow

WORKDIR /app
COPY server.py webpush.py index.html sw.js icon.png ./
COPY phone ./phone
COPY photos ./photos
COPY vendor ./vendor

# Everything Pi Calendar saves goes in /data (mount a folder there).
ENV PI_CAL_HOST=0.0.0.0 \
    PI_CAL_PORT=8081 \
    PI_CAL_DB=/data/pi-calendar.db \
    PI_CAL_BACKUPS=/data/backups \
    PI_CAL_FILES=/data/files \
    PI_CAL_WALLPAPERS=/data/wallpapers \
    PI_CAL_PUSH_KEY=/data/push-key.pem \
    PI_CAL_DATA=/data/data.json \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8081
CMD ["python3", "server.py"]
