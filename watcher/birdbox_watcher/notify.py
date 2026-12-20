"""Prompt #birdbox notifications from the watcher: one message per bout, edited as it goes,
plus milestone posts.

A bout is a run of visits with no gap longer than BOUT_GAP. Its first visit posts a message
straight away; later visits in the bout edit that same message: the count, the time span,
"went in", and the picture, swapped whenever a better frame turns up. A bout where a bird went
in shows a strip of three frames (arriving, the best one inside, leaving).

Frames are the watcher's 1080p visit stills (a keyframe every ~2 s), scored by how much of the
picture is bird: the change against the empty box just before the visit, with the floor
weighted up (a bird inside beats a head at the rim) and blurred frames penalised.

Milestones (separate posts, once per mount): the first bird inside. State lives in
DATA/state/ so a restart mid-bout keeps editing the same message.
"""
import json
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import cv2
import numpy as np

from . import config as C
from . import discord
from .enhance import enhance
from .episodes import went_in
from .store import NOT_FALSE
from .regions import masks

log = logging.getLogger(__name__)
BOUT_GAP = 15 * 60          # seconds of quiet that end a bout
EDIT_EVERY = 15             # at most one edit per this many seconds (the rest are batched)
MAX_NEW_PER_HOUR = 6        # safety valve against a misbehaving detector
SCORE_SIZE = (152, 270)     # portrait frames are scored at this size (w, h)


# ---------------------------------------------------------------- frames

def portrait(img):
    return img[:, C.CROP_X:C.CROP_X + C.CROP_W] if img.shape[1] > img.shape[0] else img


def _floor_mask():
    full = masks(C.REGIONS, 1920, 1080)["floor"]
    crop = full[:, C.CROP_X:C.CROP_X + C.CROP_W].astype(np.uint8)
    return cv2.resize(crop, SCORE_SIZE, interpolation=cv2.INTER_NEAREST).astype(bool)


def _small_grey(img):
    return cv2.GaussianBlur(cv2.cvtColor(cv2.resize(portrait(img), SCORE_SIZE), cv2.COLOR_BGR2GRAY), (3, 3), 0)


def frame_score(img, background, floor):
    """How much of the frame is bird: share of pixels changed against the empty box, the floor
    counting three times, times a sharpness factor (motion blur loses)."""
    g, b = _small_grey(img), _small_grey(background)
    gain = (np.median(b) + 1) / (np.median(g) + 1)          # exposure shifts with a bird in the hole
    changed = np.abs(np.clip(g * gain, 0, 255) - b) > 25
    area = changed.mean() + 2 * changed[floor].mean() * floor.mean()
    sharp = cv2.Laplacian(g, cv2.CV_64F).var()
    base = cv2.Laplacian(b, cv2.CV_64F).var() + 1e-6
    return float(area * min(1.0, sharp / base))


def write_jpg(path, img):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(path + ".tmp.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    os.replace(path + ".tmp.jpg", path)


def strip(imgs):
    """Side by side, each portrait frame 360x640, enhanced for viewing."""
    return np.hstack([enhance(cv2.resize(portrait(i), (360, 640))) for i in imgs])


# ---------------------------------------------------------------- the notifier

def hhmm(t):
    return datetime.fromtimestamp(t, ZoneInfo(C.TZ)).strftime("%H:%M")


class Notifier:
    def __init__(self, data_dir, mount, webhook, page_url, dry_run=False):
        self.state_dir = os.path.join(data_dir, "state")
        self.mount_dir = os.path.join(data_dir, f"mount-{mount}")
        self.webhook, self.page_url, self.dry = webhook, page_url, dry_run
        self.floor = _floor_mask()
        os.makedirs(self.state_dir, exist_ok=True)
        self.bout = self._load("bout.json") or None
        self.milestones = self._load("milestones.json") or {}
        self.new_posts = []          # times of new messages, for the hourly cap
        self.dirty, self.last_edit = False, 0.0

    def _load(self, name):
        try:
            with open(os.path.join(self.state_dir, name)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _save(self, name, obj):
        p = os.path.join(self.state_dir, name)
        with open(p + ".tmp", "w") as f:
            json.dump(obj, f)
        os.replace(p + ".tmp", p)

    # ---- episodes

    def on_episode(self, e, still_paths, peak_floor):
        """e: Episode (finished); still_paths: [(time, abs path)] saved around it."""
        if e.kind not in ("entrance", "inside"):
            return
        try:
            self._on_visit(e, still_paths, went_in(e.kind, peak_floor))
        except Exception as ex:          # notifications must never take the watcher down
            log.warning("notify failed: %r", ex)

    def _scheduled_before(self, t):
        """The latest scheduled still (every 5 min) before time t: an empty-box fallback."""
        lt = datetime.fromtimestamp(t, ZoneInfo(C.TZ))
        folder = os.path.join(self.mount_dir, "stills", lt.strftime("%Y/%m/%d"))
        try:
            names = sorted(n for n in os.listdir(folder) if n.endswith("-scheduled.jpg") and n[:6] < lt.strftime("%H%M%S"))
        except OSError:
            return None
        return os.path.join(folder, names[-1]) if names else None

    def _on_visit(self, e, still_paths, inside):
        before = [p for t, p in still_paths if t < e.start - 0.5]
        during = [p for t, p in still_paths if e.start - 0.5 <= t <= e.end + 1.5] or [p for _, p in still_paths]
        bg_path = before[0] if before else ((self.bout or {}).get("background") or self._scheduled_before(e.start))
        if not during or not bg_path:
            return
        bg = cv2.imread(bg_path)
        frames = [(p, cv2.imread(p)) for p in during]
        frames = [(p, f) for p, f in frames if f is not None]
        if bg is None or not frames:
            return
        scored = [(frame_score(f, bg, self.floor), p) for p, f in frames]
        best_score, best_path = max(scored)

        b = self.bout
        if b and e.start - b["end"] <= BOUT_GAP:
            b["end"], b["visits"] = e.end, b["visits"] + 1
        else:
            b = self.bout = {"start": e.start, "end": e.end, "visits": 1, "went_in": 0, "message": None,
                             "best_score": -1.0, "best": None, "strip": None, "background": bg_path}
        if inside:
            b["went_in"] += 1
            if best_score >= b.get("strip_score", -1.0):
                b["strip"] = [during[0], best_path, during[-1]]       # arriving, best inside, leaving
                b["strip_score"] = best_score
        if best_score > b["best_score"]:
            b["best_score"], b["best"] = best_score, best_path
        self._save("bout.json", b)
        if inside:
            self._milestone_first_inside(e, b)
        if b["message"] is None:
            self._post_bout()
        else:
            self.dirty = True            # count and span always move; edits are throttled in tick()

    def tick(self):
        """Called from the main loop: flush a pending edit once EDIT_EVERY has passed."""
        if self.dirty and self.bout and time.time() - self.last_edit >= EDIT_EVERY:
            self.dirty = False
            try:
                self._edit_bout()
            except Exception as ex:
                log.warning("notify edit failed: %r", ex)

    # ---- the bout message

    def _picture(self, b):
        out = os.path.join(self.state_dir, "bout.jpg")
        if b.get("strip"):
            imgs = [cv2.imread(p) for p in b["strip"]]
            if all(i is not None for i in imgs):
                write_jpg(out, strip(imgs))
                return out
        if b.get("best"):
            img = cv2.imread(b["best"])
            if img is not None:
                write_jpg(out, enhance(portrait(img)))
                return out
        return None

    def _embed(self, b, pic):
        span = hhmm(b["start"]) if hhmm(b["start"]) == hhmm(b["end"]) else f"{hhmm(b['start'])}–{hhmm(b['end'])}"
        n = b["visits"]
        title = ("🐦 A bird went in" if b["went_in"] else "🐦 Visit") + f" · {span}"
        desc = f"**{n} visit{'s' if n != 1 else ''}**"
        desc += f" · went in ×{b['went_in']}" if b["went_in"] else " · at the hole"
        embed = {"title": title, "description": desc, "url": self.page_url,
                 "color": 0x6FD29A if b["went_in"] else 0x3B8ED0,
                 "footer": {"text": f"updated {hhmm(time.time())}"}}
        if pic:
            embed["image"] = {"url": f"attachment://{os.path.basename(pic)}"}
        return embed

    def _post_bout(self):
        now = time.time()
        self.new_posts = [t for t in self.new_posts if t > now - 3600]
        if len(self.new_posts) >= MAX_NEW_PER_HOUR:
            log.warning("notify: hourly cap reached, bout not posted")
            return
        b = self.bout
        pic = self._picture(b)
        b["message"] = discord.post(self.webhook, {"embeds": [self._embed(b, pic)]}, [pic] if pic else [], self.dry) or "dry-run"
        self.new_posts.append(now)
        self.last_edit = now
        self._save("bout.json", b)

    def _edit_bout(self):
        b = self.bout
        pic = self._picture(b)
        discord.edit(self.webhook, b["message"] if b["message"] != "dry-run" else None,
                     {"embeds": [self._embed(b, pic)]}, [pic] if pic else [], self.dry)
        self.last_edit = time.time()

    # ---- milestones

    def _milestone_first_inside(self, e, b):
        key = f"first-inside-mount-{C.MOUNT}"
        if key in self.milestones:
            return
        self.milestones[key] = {"time": e.start, "posted": time.time()}
        self._save("milestones.json", self.milestones)
        pic = self._picture(b)
        embed = {"title": "🎉 Milestone · the first bird inside the box",
                 "description": f"{datetime.fromtimestamp(e.start, ZoneInfo(C.TZ)).strftime('%a %-d %b, %H:%M')}: "
                                "a bird went all the way in, not just to the hole.",
                 "url": self.page_url, "color": 0xF2B45C}
        if pic:
            embed["image"] = {"url": f"attachment://{os.path.basename(pic)}"}
        discord.post(self.webhook, {"embeds": [embed]}, [pic] if pic else [], self.dry)

    def seed_milestones(self, conn):
        """On start: if a bird already went in on this mount before this feature existed, mark
        the milestone reached; post it retroactively only if it happened today."""
        key = f"first-inside-mount-{C.MOUNT}"
        if key in self.milestones or conn is None:
            return
        from .episodes import WENT_IN_FLOOR
        row = conn.execute(
            "SELECT id, extract(epoch from started_at), extract(epoch from ended_at) FROM episodes "
            "WHERE mount = %s AND (kind = 'inside' OR (kind = 'entrance' AND peak_floor >= %s)) "
            f"AND {NOT_FALSE} "
            "ORDER BY started_at LIMIT 1", (C.MOUNT, WENT_IN_FLOOR)).fetchone()
        if not row:
            return
        eid, start, end = row[0], float(row[1]), float(row[2])
        today = datetime.now(ZoneInfo(C.TZ)).date()
        if datetime.fromtimestamp(start, ZoneInfo(C.TZ)).date() != today:
            self.milestones[key] = {"time": start, "posted": None, "note": "reached before notifications"}
            self._save("milestones.json", self.milestones)
            return
        stills = [(float(t), os.path.join(self.mount_dir, p)) for t, p in conn.execute(
            "SELECT extract(epoch from taken_at), path FROM stills WHERE episode_id = %s ORDER BY taken_at",
            (eid,)).fetchall()]

        class E:  # the shape on_visit needs
            pass
        e = E(); e.start, e.end, e.kind = start, end, "entrance"
        during = [p for t, p in stills if start - 0.5 <= t <= end + 1.5]
        before = [p for t, p in stills if t < start - 0.5]
        bg_path = before[0] if before else self._scheduled_before(start)
        if not during or not bg_path:
            log.info("milestone seed: no frames for episode %s", eid)
            return
        bg = cv2.imread(bg_path)
        scored = sorted(((frame_score(cv2.imread(p), bg, self.floor), p) for p in during), reverse=True)
        b = {"start": start, "end": end, "visits": 1, "went_in": 1, "strip": [during[0], scored[0][1], during[-1]],
             "best": scored[0][1]}
        self._milestone_first_inside(e, b)
