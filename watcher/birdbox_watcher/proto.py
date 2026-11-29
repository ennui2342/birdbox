"""Prototype: print per-second region activity from the live sub stream."""
import json, os, subprocess, sys, time
from collections import defaultdict

import numpy as np

from .measure import Measurer
from .regions import masks

W, H, FPS = 640, 360, 5
SRC = os.environ.get("BIRDBOX_SUB", "rtsp://192.168.0.100:8554/birdbox_sub")
REGIONS = json.load(open(os.environ.get("BIRDBOX_REGIONS", "regions.json")))


def frames():
    cmd = ["ffmpeg", "-v", "error", "-rtsp_transport", "tcp", "-i", SRC,
           "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            sys.exit(f"stream ended (ffmpeg exit {p.poll()})")
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)


def main():
    meas = Measurer(masks(REGIONS, W, H))
    sec, acc = None, defaultdict(list)
    for f in frames():
        m = meas.frame(f)
        now = int(time.time())
        if sec is not None and now != sec and acc.get("entrance"):
            row = {k: round(max(v) if k in ("entrance", "floor", "walls") else sum(v) / len(v), 3)
                   for k, v in acc.items()}
            ir = "IR " if row["saturation"] < 8 else "col"
            print(time.strftime("%H:%M:%S", time.localtime(sec)), ir,
                  f"bright {row['brightness']:5.1f}",
                  " ".join(f"{k} {row[k]:.3f}" for k in ("entrance", "floor", "walls")), flush=True)
            acc = defaultdict(list)
        sec = now
        for k, v in m.items():
            acc[k].append(v)


if __name__ == "__main__":
    main()
