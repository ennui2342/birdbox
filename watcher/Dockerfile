FROM python:3.13-slim
# Any change to this line rebuilds the apt layer: CI's layer cache otherwise keeps reusing it
# while the python:3.13-slim digest is unchanged, so Debian security fixes (here ffmpeg
# 7.1.6-0+deb13u1: CVE-2026-135736 and 53 HIGH, tm 05683ff2) never reach the image.
# apt-get upgrade also takes trixie-security fixes the base image doesn't carry yet.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
# pip is only needed to build the image. Removing it drops its vendored msgpack,
# urllib3 and setuptools/pkg_resources, which the CVE scan flags (tm eb8affee) and
# which only a pip release, not our requirements, could otherwise move.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y pip
COPY birdbox_watcher birdbox_watcher
COPY regions.json .
ARG BIRDBOX_VERSION=dev
ENV BIRDBOX_VERSION=$BIRDBOX_VERSION
RUN useradd -u 10001 -m app
USER 10001
CMD ["python", "-m", "birdbox_watcher.main"]
