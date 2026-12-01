"""Score the visit detector on labelled cases (eval/cases.json): replays each case's Frigate
segments at their true start times, resetting the comparison frame at every gap, and compares
the entrance episodes found with the labelled number of real visits.

  python -m birdbox_watcher.evaluate EVAL_DIR MOUNTS_DIR
"""
import glob, json, os, subprocess, sys

import numpy as np

from . import episodes as E
from .measure import Measurer
from .regions import masks

W, H, FPS = 640, 360, 5


def frames(path):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf", f"fps={FPS},scale={W}:{H}",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    n = W * H * 3
    while len(buf := p.stdout.read(n)) == n:
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)


def run_case(seg_files, regions):
    meas, det, found = Measurer(masks(regions, W, H)), E.EpisodeDetector(), []
    last_t = None
    for f in sorted(seg_files, key=lambda p: float(os.path.basename(p)[:-4])):
        t0 = float(os.path.basename(f)[:-4])
        meas.prev = None   # never diff across a segment boundary (or a gap)
        for i, fr in enumerate(frames(f)):
            if i < 3:      # a segment's first frames are half-decoded (missing references)
                continue
            t = t0 + i / FPS
            if last_t is not None and t <= last_t:   # segments can overlap by a frame or two
                continue
            found += det.feed(t, meas.frame(fr))
            last_t = t
    return found + det.flush()


def main(eval_dir, mounts_dir):
    cases = json.load(open(os.path.join(eval_dir, "cases.json")))["cases"]
    tot_true = tot_hit = tot_false = 0
    for c in cases:
        regions = json.load(open(os.path.join(mounts_dir, f"mount-{c['mount']}", "regions.json")))
        eps = run_case(glob.glob(os.path.join(eval_dir, "clips", c["name"], "*.mp4")), regions)
        kinds = [e.kind for e in eps]
        n_ent = kinds.count("entrance")
        hit, false = min(n_ent, c["visits"]), max(0, n_ent - c["visits"])
        tot_true += c["visits"]; tot_hit += hit; tot_false += false
        summary = ", ".join(f"{k} {kinds.count(k)}" for k in sorted(set(kinds))) or "none"
        print(f"{c['name']:8s} expect {c['visits']} visits | found: {summary:34s} -> hits {hit}/{c['visits']}, false {false}")
    print(f"TOTAL real visits found {tot_hit}/{tot_true}, false visits {tot_false}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
