"""Episode classification, pinned to behaviour seen in live tests (2026-11-29)."""
from birdbox_watcher.episodes import EpisodeDetector


def run(frames, fps=5):
    det, out, t = EpisodeDetector(), [], 0.0
    for i, m in enumerate(frames):
        t = i / fps
        out += det.feed(t, m)
    for j in range(1, 20):  # quiet tail to close any open episode
        out += det.feed(t + j / fps, quiet())
    return out + det.flush()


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
    frames = burst(10) + burst(3, walls=0.06, saturation=78) + burst(3, walls=0.06, saturation=2) + burst(20, saturation=2)
    (e,) = run(frames)
    assert e.kind == "box"


def test_single_frame_steps_are_lighting():
    # Auto-exposure steps: one or two active frames at a time at the bright hole.
    step = burst(2, entrance=0.6) + burst(3, entrance=0.01)
    frames = burst(10) + step * 4 + burst(20)
    (e,) = run(frames)
    assert e.kind == "lighting"


def test_entrance_activity_next_to_an_ir_switch_is_lighting():
    # Sustained entrance activity, but the camera switches to IR 5 s later.
    frames = burst(10) + burst(10, entrance=0.6) + burst(25) + burst(30, saturation=2)
    kinds = [e.kind for e in run(frames)]
    assert kinds == ["lighting"]


def test_visit_far_from_ir_switch_is_entrance():
    frames = burst(10) + burst(10, entrance=0.6) + burst(150) + burst(30, saturation=2)
    assert [e.kind for e in run(frames)] == ["entrance"]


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


def test_entrance_while_camera_flaps_is_lighting():
    # Two colour/IR switches in the last few minutes, then sustained entrance activity.
    flap = burst(30, saturation=2) + burst(30, saturation=78)
    frames = burst(10) + flap + burst(200) + burst(10, entrance=0.6) + burst(20)
    assert [e.kind for e in run(frames)] == ["lighting"]


def test_brief_peek_is_a_visit():
    # A blue tit's head at the rim for 0.6 s (2026-12-05: real peeks were this short).
    frames = burst(10) + burst(3, entrance=0.4) + burst(20)
    assert [e.kind for e in run(frames)] == ["entrance"]


def test_entrance_next_to_a_blackout_is_lighting():
    # The camera's IR LEDs went off (box black, brightness 115 -> 20) 4 s after hole activity.
    frames = burst(10) + burst(5, entrance=0.5) + burst(20) + burst(10, brightness=20, walls=0.8) + burst(30, brightness=20)
    assert "entrance" not in [e.kind for e in run(frames)]


def test_bird_dimming_the_box_is_not_a_blackout():
    # By day a bird in the hole dims the whole box ~35%: still a visit.
    frames = burst(10) + burst(6, entrance=0.6, brightness=75) + burst(20)
    assert [e.kind for e in run(frames)] == ["entrance"]
