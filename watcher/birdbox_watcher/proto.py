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
    src = sys.argv[1] if len(sys.argv) > 1 else SRC  # a file replays a recording
    inp = ["-rtsp_transport", "tcp", "-i", src] if src.startswith("rtsp") else ["-i", src]
    cmd = ["ffmpeg", "-v", "error", *inp,
           "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            sys.exit(f"stream ended (ffmpeg exit {p.poll()})")
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)


SRC_IS_LIVE = len(sys.argv) < 2 or sys.argv[1].startswith("rtsp")
START = int(sys.argv[2]) if len(sys.argv) > 2 else 0
clock = [0]


def main():
    meas = Measurer(masks(REGIONS, W, H))
    sec, acc = None, defaultdict(list)
    for f in frames():
        m = meas.frame(f)
        clock[0] += 1
        now = int(time.time()) if SRC_IS_LIVE else START + clock[0] // FPS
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
