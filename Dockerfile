FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-inter fontconfig fonts-crimson fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
RUN useradd -m dv && mkdir -p /data && chown dv /data
USER dv
ENV DV_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "dertevideos.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
