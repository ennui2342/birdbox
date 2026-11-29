"""Episode classification, pinned to behaviour seen in live tests (2026-11-29)."""
from birdbox_watcher.episodes import EpisodeDetector


def run(frames, fps=5):
    det, out, t = EpisodeDetector(), [], 0.0
    for i, m in enumerate(frames):
        t = i / fps
        if (e := det.feed(t, m)):
            out.append(e)
    for j in range(1, 20):  # quiet tail to close any open episode
        if (e := det.feed(t + j / fps, quiet())):
            out.append(e)
    return out


def quiet(brightness=115.0, saturation=78.0):
    return {"entrance": 0.0, "floor": 0.0, "walls": 0.0, "brightness": brightness, "saturation": saturation}


def burst(n, brightness=115.0, saturation=78.0, **regions):
    return [{**quiet(brightness, saturation), **regions} for _ in range(n)]


def test_visit_that_dims_the_box_is_still_a_visit():
    # By day a bird in the hole blocks the light: brightness 116 -> 85 must not make it "box".
    frames = burst(10) + burst(5, entrance=0.6, floor=0.2, walls=0.05, brightness=85) + burst(20)
    (e,) = run(frames)
    assert e.kind == "entrance"


def test_walls_lighting_up_is_box():
    frames = burst(10) + burst(5, entrance=0.7, walls=0.3) + burst(20)
    (e,) = run(frames)
    assert e.kind == "box"


def test_ir_switch_is_box():
    frames = burst(10) + burst(3, walls=0.06, saturation=78) + burst(3, walls=0.06, saturation=2) + burst(20)
    (e,) = run(frames)
    assert e.kind == "box"


def test_two_visits_split_by_quiet_gap():
    v = burst(15, entrance=0.5, floor=0.1)
    frames = burst(5) + v + burst(50) + v + burst(10)
    assert [e.kind for e in run(frames)] == ["entrance", "entrance"]


def test_short_blip_dropped():
    frames = burst(10) + burst(1, entrance=0.14) + burst(20)
    assert run(frames) == []


def test_floor_led_movement_is_inside():
    frames = burst(10) + burst(10, floor=0.4, entrance=0.02) + burst(20)
    (e,) = run(frames)
    assert e.kind == "inside"
