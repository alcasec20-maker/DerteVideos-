# DerteVideos — CPU image (API + workers). FFmpeg 5.1 (libx264/libass), Blender 3.4, fonts.
FROM python:3.12-slim-bookworm
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# Required packages must exist (build fails otherwise); decorative fonts are best-effort because their
# Debian package names vary between releases (fonts-crimson does not exist in bookworm).
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg blender fontconfig fonts-dejavu-core fonts-liberation2 curl ca-certificates \
    && for f in fonts-inter fonts-cardo fonts-crimson; do apt-get install -y --no-install-recommends "$f" || echo "opcional: $f no disponible"; done \
    && rm -rf /var/lib/apt/lists/* && blender --version | head -1
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt numpy pillow scipy scikit-learn
COPY backend/dertevideos ./dertevideos
# Files may arrive with the host umask (e.g. BUILD_SHA 0600 written by root): make the code readable by the
# unprivileged user, never writable.
RUN chmod -R u=rwX,go=rX /app/dertevideos && useradd -m -u 1000 dv && mkdir -p /data && chown dv /data
USER dv
ENV DV_DATA_DIR=/data DV_ENV=production DV_BLENDER_BIN=/usr/bin/blender
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://127.0.0.1:8000/healthz || exit 1
CMD ["uvicorn", "dertevideos.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
