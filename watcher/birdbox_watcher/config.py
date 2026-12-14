"""Settings from the environment. Site-specific values (stream URLs, regions, mount)
live in the deployment, not in this repo."""
import json
import os

E = os.environ.get

SUB_STREAM = E("BIRDBOX_SUB", "rtsp://127.0.0.1:8554/birdbox_sub")   # 640x360
MAIN_STREAM = E("BIRDBOX_MAIN", "rtsp://127.0.0.1:8554/birdbox")     # 1920x1080 + audio
REGIONS = json.load(open(E("BIRDBOX_REGIONS", "regions.json")))
# Camera position version: bump on every rehang/rotation, since geometry changes.
MOUNT = int(E("BIRDBOX_MOUNT", "1"))
DATA = E("BIRDBOX_DATA", "/data")
TZ = E("TZ", "Europe/London")

INFLUX_URL = E("INFLUX_URL", "")            # e.g. http://influxdb.monitoring:8086; empty = off
INFLUX_DB = E("INFLUX_DB", "birdbox")
PG_DSN = E("PG_DSN", "")                    # empty = off
MQTT_HOST = E("MQTT_HOST", "")              # empty = off
MQTT_PORT = int(E("MQTT_PORT", "1883"))
MQTT_PREFIX = E("MQTT_PREFIX", "birdbox")
DISCORD_WEBHOOK = E("DISCORD_WEBHOOK", "")  # #birdbox; empty = no notifications
PAGE_URL = E("BIRDBOX_PAGE_URL", "https://zephyr.ecafe.org/nestbox/")

FPS = 5
W, H = 640, 360
STALL_SECONDS = 60          # no frames/audio for this long: exit non-zero (fail loud)
STILL_EVERY = int(E("BIRDBOX_STILL_EVERY", "300"))   # unconditional 1080p still, seconds
MINUTE_FRAME_EVERY = int(E("BIRDBOX_MINUTE_EVERY", "60"))  # portrait timelapse frame, seconds
# Portrait crop of the 1080p frame for everything people look at (x offset, width): the
# entrance hole and the whole floor. Mount-specific: re-check after a rehang.
CROP_X, CROP_W = (int(v) for v in E("BIRDBOX_CROP", "656,608").split(","))
VISIT_PAD = 5               # seconds of 1080p keyframes kept either side of an episode
