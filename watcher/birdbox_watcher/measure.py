"""Per-frame measurements on the low-res stream: no ML, just differencing.

For each frame: per-region activity (share of pixels that changed since the previous
frame by more than a threshold), mean brightness, and colour saturation (near zero means
the camera is in IR mode). Aggregated per second by the caller."""
import cv2
import numpy as np

DIFF_THRESHOLD = 18  # grey levels, after blur


class Measurer:
    def __init__(self, region_masks):
        self.masks = region_masks
        self.prev = None

    def frame(self, bgr):
        grey = cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        sat = float(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1].mean())
        m = {"brightness": float(grey.mean()), "saturation": sat}
        if self.prev is not None:
            changed = cv2.absdiff(grey, self.prev) > DIFF_THRESHOLD
            for name, mask in self.masks.items():
                m[name] = float(changed[mask].mean())
        self.prev = grey
        return m
