FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY birdbox_watcher birdbox_watcher
COPY regions.json .
ARG BIRDBOX_VERSION=dev
ENV BIRDBOX_VERSION=$BIRDBOX_VERSION
RUN useradd -u 10001 -m app
USER 10001
CMD ["python", "-m", "birdbox_watcher.main"]
