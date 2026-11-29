"""Replay a recording through measure + episodes and print the episodes found."""
import json, os, subprocess, sys

import numpy as np

from .episodes import EpisodeDetector
from .measure import Measurer
from .regions import masks

W, H, FPS = 640, 360, 5


def frames(path):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps={FPS},scale={W}:{H}",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    n = W * H * 3
    while len(buf := p.stdout.read(n)) == n:
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)


def episodes(path, regions):
    meas, det = Measurer(masks(regions, W, H)), EpisodeDetector()
    t = 0.0
    for t_i, f in enumerate(frames(path)):
        t = t_i / FPS
        if (e := det.feed(t, meas.frame(f))):
            yield e
    if det.cur:  # flush an episode still open at the end of the file
        if (e := det.feed(t + 60, {"entrance": 0, "floor": 0, "walls": 0,
                                   "brightness": det.cur.brightness[-1], "saturation": 50})):
            yield e


if __name__ == "__main__":
    regions = json.load(open(os.environ.get("BIRDBOX_REGIONS", "regions.json")))
    for e in episodes(sys.argv[1], regions):
        print(f"{e.start:6.1f}-{e.end:6.1f}s {e.kind:8s} first={e.first:8s} "
              + " ".join(f"{r}={e.peak[r]:.2f}" for r in ("entrance", "floor", "walls")))
