"""Named image regions as normalised polygons, rasterised to masks for a frame size."""
import cv2
import numpy as np


def masks(regions, width, height):
    """regions: {name: [[x, y], ...]} in 0-1 coordinates. Returns {name: bool mask}.

    'walls' is everything not in another region."""
    out = {}
    for name, poly in regions.items():
        pts = np.array([[x * width, y * height] for x, y in poly], dtype=np.int32)
        m = np.zeros((height, width), np.uint8)
        cv2.fillPoly(m, [pts], 1)
        out[name] = m.astype(bool)
    rest = np.ones((height, width), bool)
    for m in out.values():
        rest &= ~m
    out["walls"] = rest
    return out
