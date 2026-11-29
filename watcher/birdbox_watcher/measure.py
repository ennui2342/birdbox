"""Per-frame measurements on the low-res stream: no ML, just differencing.

For each frame: per-region activity (share of pixels that changed since the previous
frame by more than a threshold), mean brightness, and colour saturation (near zero means
the camera is in IR mode). Aggregated per second by the caller.

The previous frame is scaled to match the current frame's exposure before differencing
(as allsky-meteors does with its neighbours): when something darkens the entrance hole the
camera's auto-exposure brightens the whole picture, which would otherwise show up as
activity everywhere. The gain is the median ratio over the walls, so the thing actually
moving doesn't skew it."""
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
            walls = self.masks["walls"]
            gain = float(np.median(grey[walls].astype(np.float32) + 1)
                         / np.median(self.prev[walls].astype(np.float32) + 1))
            m["gain"] = gain
            prev = np.clip(self.prev.astype(np.float32) * gain, 0, 255).astype(np.uint8)
            changed = cv2.absdiff(grey, prev) > DIFF_THRESHOLD
            for name, mask in self.masks.items():
                m[name] = float(changed[mask].mean())
        self.prev = grey
        return m
