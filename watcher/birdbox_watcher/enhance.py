"""Presentation-only image enhancement: denoise + local contrast + sharpen.

Applied to what people see (page stills, Discord pictures, timelapse/clip frames), NEVER to
the stored archive stills/minute frames, which stay raw as training data for a future
box-specific model. The camera's encoder is locked to a low quality (q7, ~650 kbit/s) with no
way to change it (see DESIGN.md), so we recover what we can on our side.

enhance() works on luma only, so chroma grain stays calm; at night (IR) it drops chroma
entirely to read as clean greyscale. FFMPEG_VF is the equivalent for video (hqdn3d + unsharp)
added to the renderer's timelapse/clip encodes.
"""
import cv2
import numpy as np

# For the renderer's ffmpeg video encodes (timelapse, clips): denoise then mild sharpen.
FFMPEG_VF = "hqdn3d=4:3:6:4,unsharp=5:5:0.7:3:3:0.0"
IR_SATURATION = 8.0


def enhance(bgr, strength="full"):
    """strength 'full' = denoise+contrast+sharpen (raw camera frames);
    'light' = contrast+sharpen only (for already-smooth inputs like the median nest frame)."""
    ir = float(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1].mean()) < IR_SATURATION
    y, cr, cb = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb))
    if strength == "full":
        y = cv2.fastNlMeansDenoising(y, None, h=(10 if ir else 6), templateWindowSize=7, searchWindowSize=21)
    y = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(y)
    blur = cv2.GaussianBlur(y, (0, 0), 1.2)
    y = cv2.addWeighted(y, 1.6, blur, -0.6, 0)
    if ir:
        cr[:] = 128
        cb[:] = 128
    elif strength == "full":
        cr = cv2.fastNlMeansDenoising(cr, None, 4)
        cb = cv2.fastNlMeansDenoising(cb, None, 4)
    return cv2.cvtColor(cv2.merge([y, cr, cb]), cv2.COLOR_YCrCb2BGR)
