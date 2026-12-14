import cv2
import numpy as np

from birdbox_watcher.enhance import enhance


def grey_noisy(v):
    """A flat grey patch with luma-only noise (saturation ~0, like a real IR frame)."""
    rng = np.random.default_rng(0)
    n = rng.integers(-30, 30, (400, 300, 1))
    return np.clip(np.full((400, 300, 3), v, int) + n, 0, 255).astype(np.uint8)


def colour_edge():
    rng = np.random.default_rng(1)
    img = np.full((400, 300, 3), (90, 110, 130), np.uint8)
    cv2.putText(img, "EDGE", (30, 210), cv2.FONT_HERSHEY_SIMPLEX, 2, (210, 210, 210), 3)
    return np.clip(img.astype(int) + rng.integers(-20, 20, img.shape), 0, 255).astype(np.uint8)


def test_shape_dtype_preserved_and_image_changes():
    img = colour_edge()
    out = enhance(img)
    assert out.shape == img.shape and out.dtype == np.uint8
    assert not np.array_equal(out, img)


def test_ir_frame_comes_out_greyscale():
    b, g, r = cv2.split(enhance(grey_noisy(40)))
    assert np.allclose(b, g, atol=2) and np.allclose(g, r, atol=2)   # chroma dropped


def test_full_denoise_smoother_than_light_on_flat_noise():
    img = grey_noisy(120)
    full = cv2.cvtColor(enhance(img, "full"), cv2.COLOR_BGR2GRAY)
    light = cv2.cvtColor(enhance(img, "light"), cv2.COLOR_BGR2GRAY)
    assert full.std() < light.std()          # NLM in 'full' removes noise 'light' keeps


def test_enhance_sharpens_edges():
    img = cv2.GaussianBlur(colour_edge(), (0, 0), 1.5)
    sharp = lambda x: cv2.Laplacian(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
    assert sharp(enhance(img)) > sharp(img)
