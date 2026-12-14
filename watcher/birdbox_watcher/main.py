"""The watcher: measure the bird box stream, find episodes, capture stills and audio,
store everything, tell Home Assistant. Exits non-zero if any stream stalls (fail loud:
"no frames" must never look like "empty box")."""
import logging
import os
import queue
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

import cv2

from . import config as C
from .episodes import EpisodeDetector
from .measure import Measurer
from .mqtt import Mqtt
from .notify import Notifier
from .regions import masks
from .store import Files, Influx, Postgres
from .streams import Audio, Keyframes, LowRes

VERSION = os.environ.get("BIRDBOX_VERSION", "dev")
HEARTBEAT = "/tmp/heartbeat"
log = logging.getLogger("birdbox")


class LowResWork:
    """Runs in the low-res reader thread: CPU work only, results go to the queue."""
    def __init__(self, q):
        self.q, self.meas, self.det = q, Measurer(masks(C.REGIONS, C.W, C.H)), EpisodeDetector()
        self.sec, self.acc, self.active = None, defaultdict(list), False

    def __call__(self, t, frame):
        m = self.meas.frame(frame)
        for e in self.det.feed(t, m):
            self.q.put(("episode", e))
        if (self.det.cur is not None) != self.active:
            self.active = not self.active
            self.q.put(("active", self.active))
        s = int(t)
        if self.sec is not None and s != self.sec and self.acc.get("entrance"):
            a = self.acc
            self.q.put(("second", self.sec, {
                **{r: max(a[r]) for r in ("entrance", "floor", "walls")},
                "brightness": sum(a["brightness"]) / len(a["brightness"]),
                "saturation": sum(a["saturation"]) / len(a["saturation"])}))
            self.acc = defaultdict(list)
        self.sec = s
        for k, v in m.items():
            self.acc[k].append(v)


def portrait(jpg):
    """Centred portrait crop of a 1080p keyframe (hole + floor) for the timelapse."""
    import numpy as np
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    crop = img[:, C.CROP_X:C.CROP_X + C.CROP_W]
    return cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("birdbox watcher %s, mount %d", VERSION, C.MOUNT)
    files = Files(C.DATA, C.MOUNT)
    influx = Influx(C.INFLUX_URL, C.INFLUX_DB, C.MOUNT)
    pg = Postgres(C.PG_DSN, C.MOUNT)
    mq = Mqtt(C.MQTT_HOST, C.MQTT_PORT, C.MQTT_PREFIX)
    notifier = Notifier(C.DATA, C.MOUNT, C.DISCORD_WEBHOOK, C.PAGE_URL)
    try:
        notifier.seed_milestones(pg.conn)
    except Exception as ex:
        log.warning("milestone seed failed: %r", ex)
    q = queue.Queue()

    readers = [LowRes(C.SUB_STREAM, C.W, C.H, C.FPS, LowResWork(q)),
               Keyframes(C.MAIN_STREAM),
               Audio(C.MAIN_STREAM, files.audio_dir, lambda t, db: q.put(("audio", t, db)))]
    keyframes = readers[1]
    for r in readers:
        r.start()

    pending = []            # (save_after, episode, episode_id): visit stills to save once padded
    last_still, last_flush, last_minute, day = time.time(), time.time(), 0.0, None
    visits = pg.visits_today(C.TZ)
    mq.pub("visits_today", visits)
    mq.pub("activity", "OFF")

    while True:
        try:
            ev = q.get(timeout=1)
        except queue.Empty:
            ev = None
        now = time.time()
        # Heartbeat for the k8s liveness probe: catches a hung main loop, which the stream
        # stall check (below) can't.
        os.utime(HEARTBEAT) if os.path.exists(HEARTBEAT) else open(HEARTBEAT, "w").close()

        if ev:
            kind = ev[0]
            if kind == "second":
                _, t, a = ev
                influx.point("activity", t, ir=a["saturation"] < 8.0, **a)
            elif kind == "audio":
                influx.point("audio", ev[1], dbfs=ev[2])
            elif kind == "active":
                mq.pub("activity", "ON" if ev[1] else "OFF")
            elif kind == "episode":
                e = ev[1]
                eid = pg.episode(e, VERSION)
                log.info("episode %s %.1fs %s peaks %s", e.kind, e.end - e.start, e.first,
                         {k: round(v, 2) for k, v in e.peak.items()})
                pending.append((e.end + C.VISIT_PAD + 1, e, eid))
                if e.kind == "entrance":
                    visits += 1
                    mq.pub("visits_today", visits)
                    mq.pub("last_visit", iso(e.start))

        for item in [p for p in pending if p[0] <= now]:
            pending.remove(item)
            _, e, eid = item
            saved = []
            for t, jpg in keyframes.between(e.start - C.VISIT_PAD, e.end + C.VISIT_PAD):
                rel = files.still(t, f"visit-{e.kind}", jpg)
                pg.still(t, "visit", rel, eid)
                saved.append((t, os.path.join(files.root, rel)))
            notifier.on_episode(e, saved, e.peak["floor"])

        notifier.tick()

        if now - last_minute >= C.MINUTE_FRAME_EVERY and (k := keyframes.latest()):
            last_minute = now
            files.minute(k[0], portrait(k[1]))

        if now - last_still >= C.STILL_EVERY and (k := keyframes.latest()):
            last_still = now
            pg.still(k[0], "scheduled", files.still(k[0], "scheduled", k[1]))

        today = time.strftime("%Y-%m-%d")
        if today != day:
            if day is not None:
                visits = 0
                mq.pub("visits_today", 0)
            day = today

        if now - last_flush >= 5:
            influx.flush()
            last_flush = now

        for r in readers:
            if r.error or now - r.last > C.STALL_SECONDS:
                log.error("%s stalled (%s): exiting so the pod restarts and alerts",
                          r.name, r.error or f"no data for {now - r.last:.0f}s")
                mq.pub("status", "offline")
                influx.flush()
                sys.exit(1)


if __name__ == "__main__":
    main()
