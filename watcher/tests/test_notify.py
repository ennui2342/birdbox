"""Notifier logic with synthetic frames and Discord in dry-run (no network)."""
import os

import cv2
import numpy as np
import pytest

from birdbox_watcher import notify as N
from birdbox_watcher.episodes import Episode, went_in


def box():
    """A textured 'empty box' 1080p frame (texture so blur is measurable)."""
    rng = np.random.default_rng(1)
    img = (rng.integers(80, 170, (1080, 1920, 3))).astype(np.uint8)
    return cv2.GaussianBlur(img, (3, 3), 0)


def with_bird(img, x, y, w, h):
    out = img.copy()
    cv2.ellipse(out, (x, y), (w, h), 0, 0, 360, (70, 40, 20), -1)   # a bird, dark against the mid-grey box (real ones contrast more: a bright hole, a pale floor)
    return out


@pytest.fixture
def dirs(tmp_path):
    paths = {}
    bg = box()
    paths["bg"] = str(tmp_path / "bg.jpg"); cv2.imwrite(paths["bg"], bg)
    # A head at the rim of the hole (top centre) vs a bird on the floor (centre, lower).
    paths["rim"] = str(tmp_path / "rim.jpg"); cv2.imwrite(paths["rim"], with_bird(bg, 960, 60, 60, 40))
    paths["in"] = str(tmp_path / "in.jpg"); cv2.imwrite(paths["in"], with_bird(bg, 960, 760, 150, 90))
    paths["blur"] = str(tmp_path / "blur.jpg"); cv2.imwrite(paths["blur"], cv2.GaussianBlur(with_bird(bg, 960, 760, 150, 90), (61, 61), 0))
    return tmp_path, paths


def test_went_in_threshold():
    assert went_in("entrance", 0.66) and went_in("inside", 0.0)
    assert not went_in("entrance", 0.0) and not went_in("entrance", 0.28)   # a dangling finger
    assert not went_in("lighting", 0.9)


def test_bird_inside_scores_above_head_at_rim_and_sharp_above_blurred(dirs):
    _, p = dirs
    floor, bg = N._floor_mask(), cv2.imread(p["bg"])
    rim = N.frame_score(cv2.imread(p["rim"]), bg, floor)
    inside = N.frame_score(cv2.imread(p["in"]), bg, floor)
    blurred = N.frame_score(cv2.imread(p["blur"]), bg, floor)
    assert inside > rim > 0
    assert inside > blurred


def ep(start, kind="entrance", floor=0.0, secs=3.0):
    e = Episode(start=start); e.end, e.kind = start + secs, kind
    e.peak["floor"] = floor
    return e


def test_bout_posts_once_then_edits_and_a_gap_starts_a_new_bout(dirs, monkeypatch):
    tmp, p = dirs
    calls = []
    monkeypatch.setattr(N.discord, "post", lambda *a, **k: calls.append("post") or "m1")
    monkeypatch.setattr(N.discord, "edit", lambda *a, **k: calls.append("edit"))
    n = N.Notifier(str(tmp), 2, "https://example.invalid/hook", "https://page")
    t0 = 1_800_000_000.0
    n.on_episode(ep(t0), [(t0 - 3, p["bg"]), (t0 + 1, p["rim"])], 0.0)
    n.on_episode(ep(t0 + 60), [(t0 + 57, p["bg"]), (t0 + 61, p["rim"])], 0.0)
    n.last_edit = 0; n.tick()
    assert calls == ["post", "edit"] and n.bout["visits"] == 2
    n.on_episode(ep(t0 + 60 + N.BOUT_GAP + 10), [(t0 + 60 + N.BOUT_GAP + 7, p["bg"]), (t0 + 60 + N.BOUT_GAP + 11, p["rim"])], 0.0)
    assert calls == ["post", "edit", "post"] and n.bout["visits"] == 1


def test_going_in_upgrades_the_picture_and_posts_the_milestone_once(dirs, monkeypatch):
    tmp, p = dirs
    posts = []
    monkeypatch.setattr(N.discord, "post", lambda w, payload, files=(), dry=False: posts.append(payload["embeds"][0]["title"]) or "m")
    monkeypatch.setattr(N.discord, "edit", lambda *a, **k: None)
    n = N.Notifier(str(tmp), 2, "https://example.invalid/hook", "https://page")
    t0 = 1_800_000_000.0
    n.on_episode(ep(t0), [(t0 - 3, p["bg"]), (t0 + 1, p["rim"])], 0.0)
    assert n.bout["best"] == p["rim"]
    n.on_episode(ep(t0 + 30, floor=0.66), [(t0 + 27, p["bg"]), (t0 + 31, p["rim"]), (t0 + 32, p["in"]), (t0 + 33, p["rim"])], 0.66)
    assert n.bout["best"] == p["in"] and n.bout["went_in"] == 1
    assert n.bout["strip"] == [p["rim"], p["in"], p["rim"]]
    n.on_episode(ep(t0 + 90, floor=0.7), [(t0 + 87, p["bg"]), (t0 + 92, p["in"])], 0.7)
    assert sum("Milestone" in t for t in posts) == 1


def test_hourly_cap(dirs, monkeypatch):
    tmp, p = dirs
    posts = []
    monkeypatch.setattr(N.discord, "post", lambda *a, **k: posts.append(1) or "m")
    n = N.Notifier(str(tmp), 2, "https://example.invalid/hook", "https://page")
    t0 = 1_800_000_000.0
    for i in range(N.MAX_NEW_PER_HOUR + 3):
        t = t0 + i * (N.BOUT_GAP + 10)
        n.on_episode(ep(t), [(t - 3, p["bg"]), (t + 1, p["rim"])], 0.0)
    assert len(posts) == N.MAX_NEW_PER_HOUR


def test_falls_back_to_a_scheduled_still_when_no_frame_before_the_visit(dirs, monkeypatch):
    tmp, p = dirs
    posts = []
    monkeypatch.setattr(N.discord, "post", lambda *a, **k: posts.append(1) or "m")
    n = N.Notifier(str(tmp), 2, "https://example.invalid/hook", "https://page")
    t0 = 1_800_000_000.0
    from datetime import datetime
    lt = datetime.fromtimestamp(t0 - 120, N.ZoneInfo(N.C.TZ))
    sched_dir = tmp / "mount-2" / "stills" / lt.strftime("%Y/%m/%d"); sched_dir.mkdir(parents=True)
    sched = sched_dir / (lt.strftime("%H%M%S") + "-scheduled.jpg"); cv2.imwrite(str(sched), cv2.imread(p["bg"]))
    # A long visit: the buffer no longer had anything from before it started.
    n.on_episode(ep(t0, floor=0.66, secs=70), [(t0 + 40, p["in"]), (t0 + 42, p["rim"])], 0.66)
    assert posts and n.bout["background"] == str(sched)
