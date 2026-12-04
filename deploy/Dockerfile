# DerteVideos — CPU image (API + workers). FFmpeg 5.1 (libx264/libass), Blender 3.4, fonts.
FROM python:3.12-slim-bookworm
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg blender fontconfig fonts-crimson fonts-inter fonts-dejavu-core curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt numpy pillow scipy scikit-learn
COPY backend/dertevideos ./dertevideos
RUN useradd -m -u 1000 dv && mkdir -p /data && chown dv /data
USER dv
ENV DV_DATA_DIR=/data DV_ENV=production DV_BLENDER_BIN=/usr/bin/blender
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://127.0.0.1:8000/healthz || exit 1
CMD ["uvicorn", "dertevideos.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
