FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ ./app/

RUN mkdir -p /cache /data
ENV MEDIA_DIR=/media \
    CACHE_DIR=/cache \
    DATA_DIR=/data \
    TV_DIR=/tv \
    AUDIO_BITRATE=192k \
    PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
