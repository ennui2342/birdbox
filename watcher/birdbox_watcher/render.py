"""The renderer: turns the watcher's data into the public page's files and the #birdbox posts.

Two modes, two k8s CronJobs (the cluster's SCHEDULE.md: near-live work may run at any hour,
daily batch work only in the 02:00-05:00 app jobs window):
  --live     every 15 min, cheap: public/today.json, public/latest.jpg, public/season.json
             (actogram data), public/days.json, and one "first visit today" #birdbox post.
  --nightly  02:10 UK: for each finished day not yet done (yesterday, plus a catch-up): the
             day's portrait timelapse, the nest frame (median of the day's daylight frames, so
             birds vanish), the best clips (fetched from Frigate), summary.json; the season
             construction film; and the #birdbox digest for yesterday.

Everything public goes under DATA/public/ (served read-only by birdbox-web as /nestbox/);
nothing from the raw archive is published. State (what's been posted) is DATA/state/.

  python -m birdbox_watcher.render --live|--nightly [--dry-run]   (--dry-run prints Discord payloads)
"""
import glob
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import cv2
import numpy as np

from . import config as C

log = logging.getLogger("render")
TZ = ZoneInfo(C.TZ)
PUBLIC = os.path.join(C.DATA, "public")
STATE = os.path.join(C.DATA, "state")
MOUNT_DIR = os.path.join(C.DATA, f"mount-{C.MOUNT}")
FRIGATE = os.environ.get("FRIGATE_URL", "")              # e.g. http://192.168.0.100:5001
DISCORD = os.environ.get("DISCORD_WEBHOOK", "")
PAGE_URL = os.environ.get("BIRDBOX_PAGE_URL", "https://zephyr.ecafe.org/nestbox/")
# The first day this mount counts from (earlier days belong to another camera position).
MOUNT_SINCE = date.fromisoformat(os.environ.get("BIRDBOX_MOUNT_SINCE", "2026-12-01"))
BEST_CLIPS = 3
CATCHUP_DAYS = 14
VISIT_KINDS = ("entrance", "inside")
DRY_RUN = "--dry-run" in sys.argv


# ---------------------------------------------------------------- data access

def pg():
    import psycopg
    return psycopg.connect(C.PG_DSN, autocommit=True)


def day_bounds(d):
    start = datetime(d.year, d.month, d.day, tzinfo=TZ)
    return start, start + timedelta(days=1)


def episodes(conn, d):
    a, b = day_bounds(d)
    rows = conn.execute(
        "SELECT id, extract(epoch from started_at), extract(epoch from ended_at), kind, "
        "peak_entrance, peak_floor FROM episodes WHERE mount = %s AND started_at >= %s "
        "AND started_at < %s ORDER BY started_at", (C.MOUNT, a, b)).fetchall()
    return [dict(id=r[0], start=float(r[1]), end=float(r[2]), kind=r[3],
                 entrance=r[4] or 0.0, floor=r[5] or 0.0) for r in rows]


def visit_stills(conn, episode_id):
    rows = conn.execute("SELECT extract(epoch from taken_at), path FROM stills WHERE episode_id = %s "
                        "ORDER BY taken_at", (episode_id,)).fetchall()
    return [(float(t), os.path.join(MOUNT_DIR, p)) for t, p in rows]


def ir_minutes(d):
    """Minute index (0-1439, local time) -> True if the camera was in IR, from InfluxDB."""
    if not C.INFLUX_URL:
        return {}
    a, b = day_bounds(d)
    q = (f"SELECT mean(saturation) FROM activity WHERE mount='{C.MOUNT}' AND "
         f"time >= {int(a.timestamp())}s AND time < {int(b.timestamp())}s GROUP BY time(1m) fill(none)")
    url = f"{C.INFLUX_URL}/query?" + urllib.parse.urlencode({"db": C.INFLUX_DB, "q": q, "epoch": "s"})
    out = {}
    try:
        res = json.load(urllib.request.urlopen(url, timeout=20))["results"][0]
        for t, sat in (res.get("series") or [{"values": []}])[0]["values"]:
            lt = datetime.fromtimestamp(t, TZ)
            out[lt.hour * 60 + lt.minute] = sat is not None and sat < 8.0
    except Exception as e:
        log.warning("influx query failed: %s", e)
    return out


# ---------------------------------------------------------------- helpers

def portrait(img):
    """Portrait crop of a 1080p landscape frame; portrait frames pass through."""
    h, w = img.shape[:2]
    if w <= h:
        return img
    x, cw = (C.CROP_X, C.CROP_W) if w == 1920 else (int(w * C.CROP_X / 1920), int(w * C.CROP_W / 1920))
    return img[:, x:x + cw]


def write_jpg(path, img, quality=85):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp.jpg"
    cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    os.replace(tmp, path)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def hhmm(t):
    return datetime.fromtimestamp(t, TZ).strftime("%H:%M")


def day_frames(d):
    """The day's timelapse frames: 1080p portrait minute frames, or for days before those
    existed, the 1080p scheduled stills (every 5 min)."""
    folder = os.path.join(MOUNT_DIR, "minute", d.strftime("%Y/%m/%d"))
    frames = sorted(glob.glob(os.path.join(folder, "*.jpg")))
    if frames:
        first = cv2.imread(frames[0])
        if first is not None and first.shape[0] > first.shape[1] and first.shape[0] >= 720:
            return frames
    return sorted(glob.glob(os.path.join(MOUNT_DIR, "stills", d.strftime("%Y/%m/%d"), "*-scheduled.jpg")))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


# ---------------------------------------------------------------- day products

def timelapse(d, frames, out):
    """Portrait H.264 timelapse of the day at 24 fps (a minute a frame: ~1 min of video)."""
    if len(frames) < 10:
        return False
    tmpdir = out + ".frames"
    shutil.rmtree(tmpdir, ignore_errors=True)
    os.makedirs(tmpdir)
    for i, f in enumerate(frames):
        img = cv2.imread(f)
        if img is None:
            continue
        write_jpg(os.path.join(tmpdir, f"{i:05d}.jpg"), portrait(img), 90)
    fps = 24 if len(frames) > 600 else 12
    ffmpeg("-framerate", str(fps), "-pattern_type", "glob", "-i", os.path.join(tmpdir, "*.jpg"),
           "-vf", "scale=-2:960", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", out)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return True


def nest_frame(d, frames, ir, out):
    """Median of the day's daylight (colour) frames: moving things, birds included, vanish,
    leaving the nest as it stood that day. One frame a day = the construction film."""
    day = []
    for f in frames:
        name = os.path.basename(f)
        try:
            minute = int(name[:2]) * 60 + int(name[2:4])
        except ValueError:
            continue
        if ir and ir.get(minute, True):
            continue
        img = cv2.imread(f)
        if img is not None:
            day.append(cv2.resize(portrait(img), (304, 540)))
    if len(day) < 5:
        return False
    step = max(1, len(day) // 120)           # at most ~120 frames into the median
    med = np.median(np.stack(day[::step]), axis=0).astype(np.uint8)
    write_jpg(out, cv2.resize(med, (608, 1080), interpolation=cv2.INTER_CUBIC), 90)
    return True


def best_visits(eps, n=BEST_CLIPS):
    """Most worth watching first: going in beats peeking, then longer, then stronger."""
    vis = [e for e in eps if e["kind"] in VISIT_KINDS]
    score = lambda e: (e["floor"] > 0.1, min(e["end"] - e["start"], 30), e["entrance"] + e["floor"])
    return sorted(sorted(vis, key=score, reverse=True)[:n], key=lambda e: e["start"])


def best_still(conn, e):
    """The visit still that differs most from the first one (taken before the bird arrived):
    the moment the bird fills the picture most. Portrait-cropped, or None."""
    stills = [p for _, p in visit_stills(conn, e["id"])]
    imgs = [(p, cv2.imread(p)) for p in stills]
    imgs = [(p, portrait(i)) for p, i in imgs if i is not None]
    if not imgs:
        return None
    base = cv2.cvtColor(cv2.resize(imgs[0][1], (152, 270)), cv2.COLOR_BGR2GRAY).astype(np.int16)
    def change(img):
        g = cv2.cvtColor(cv2.resize(img, (152, 270)), cv2.COLOR_BGR2GRAY).astype(np.int16)
        return float(np.mean(np.abs(g - base)))
    return max(imgs[1:] or imgs, key=lambda pi: change(pi[1]))[1]


def clip(e, out_mp4, out_jpg, poster=None):
    """Fetch the visit's footage from Frigate (1080p + audio), crop to portrait, 720 wide."""
    if not FRIGATE:
        return False
    a, b = e["start"] - 3, e["end"] + 3
    raw = out_mp4 + ".raw.mp4"
    try:
        urllib.request.urlretrieve(f"{FRIGATE}/api/birdbox/start/{a:.2f}/end/{b:.2f}/clip.mp4", raw)
        ffmpeg("-i", raw, "-vf", f"crop={C.CROP_W}:1080:{C.CROP_X}:0,scale=-2:1080",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-c:a", "aac", "-b:a", "48k",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4)
        if poster is not None:
            write_jpg(out_jpg, poster)
        else:
            ffmpeg("-ss", f"{(b - a) / 2:.1f}", "-i", out_mp4, "-frames:v", "1", "-q:v", "3", out_jpg)
        return True
    except Exception as e2:
        log.warning("clip %s failed: %s", e["id"], e2)
        return False
    finally:
        if os.path.exists(raw):
            os.remove(raw)


def day_summary(d, eps, ir):
    vis = [e for e in eps if e["kind"] in VISIT_KINDS]
    switches = sorted(m for m in ir if m - 1 in ir and ir[m] != ir[m - 1])
    return {
        "date": d.isoformat(),
        "visits": sum(1 for e in vis if e["kind"] == "entrance"),
        "inside": sum(1 for e in vis if e["kind"] == "inside"),
        "first_visit": hhmm(vis[0]["start"]) if vis else None,
        "last_visit": hhmm(vis[-1]["start"]) if vis else None,
        "light": [f"{m // 60:02d}:{m % 60:02d}" for m in switches],
    }


def actogram_row(d, eps, ir):
    """One actogram row: night minutes (IR) as ranges, visits as minutes. Local time."""
    night, start = [], None
    for m in range(1440):
        is_night = ir.get(m)
        if is_night and start is None:
            start = m
        if not is_night and start is not None:
            night.append([start, m]); start = None
    if start is not None:
        night.append([start, 1440])
    def minutes(kind):
        out = []
        for e in eps:
            if e["kind"] == kind:
                lt = datetime.fromtimestamp(e["start"], TZ)
                out.append(lt.hour * 60 + lt.minute + round(lt.second / 60, 2))
        return out
    known, start = [], None          # minute ranges with data (blank on the chart otherwise)
    for m in range(1441):
        has = m < 1440 and m in ir
        if has and start is None:
            start = m
        if not has and start is not None:
            known.append([start, m]); start = None
    return {"date": d.isoformat(), "night": night, "known": known,
            "visits": minutes("entrance"), "inside": minutes("inside")}


def actogram_png(rows, out, width=720, row_h=9):
    """The actogram as a picture (for Discord): one row per day, a pixel column per 2 min."""
    h = 22 + len(rows) * row_h
    img = np.full((h, width + 70, 3), (24, 18, 14), np.uint8)
    sx = width / 1440
    for i, r in enumerate(rows):
        y0 = 22 + i * row_h
        for a, b in r.get("known", [[0, 1440]]):                                            # day
            cv2.rectangle(img, (70 + int(a * sx), y0), (70 + int(b * sx), y0 + row_h - 2), (122, 79, 58), -1)  # day (BGR of #3a4f7a)
        for a, b in r["night"]:
            cv2.rectangle(img, (70 + int(a * sx), y0), (70 + int(b * sx), y0 + row_h - 2), (74, 31, 28), -1)  # night (BGR of #1c1f4a)
        for m in r["inside"]:
            x = 70 + int(m * sx); cv2.line(img, (x, y0), (x, y0 + row_h - 3), (230, 200, 90), 2)
        for m in r["visits"]:
            x = 70 + int(m * sx); cv2.line(img, (x, y0), (x, y0 + row_h - 3), (60, 200, 255), 2)
        label = date.fromisoformat(r["date"]).strftime("%a %d %b")
        cv2.putText(img, label, (4, y0 + row_h - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (200, 200, 200), 1, cv2.LINE_AA)
    for hr in range(0, 25, 6):
        x = 70 + int(hr * 60 * sx)
        cv2.putText(img, f"{hr:02d}", (x - (14 if hr == 24 else 6), 14), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (200, 200, 200), 1, cv2.LINE_AA)
    write_jpg(out, img, 92)


# ---------------------------------------------------------------- Discord

def post(payload, files=()):
    """Post to the #birdbox webhook with optional image attachments (multipart)."""
    if DRY_RUN or not DISCORD:
        log.info("discord %s: %s files=%s", "dry-run" if DRY_RUN else "off",
                 json.dumps(payload)[:400], [os.path.basename(f) for f in files])
        return
    boundary = uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
             f"Content-Type: application/json\r\n\r\n{json.dumps(payload)}\r\n".encode()]
    for i, f in enumerate(files):
        with open(f, "rb") as fh:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; "
                         f"filename=\"{os.path.basename(f)}\"\r\nContent-Type: image/jpeg\r\n\r\n".encode()
                         + fh.read() + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    # Discord's Cloudflare front rejects Python's default User-Agent (error 1010, HTTP 403).
    req = urllib.request.Request(DISCORD, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                                          "User-Agent": "DiscordBot (https://github.com/ennui2342/birdbox, 1.0)"})
    urllib.request.urlopen(req, timeout=30).read()


def digest(d, summ, best_jpg, acto_jpg):
    parts = [f"**{summ['visits']} visit{'s' if summ['visits'] != 1 else ''}**"]
    if summ["inside"]:
        parts.append(f"**{summ['inside']}** inside")
    if summ["first_visit"]:
        span = summ["first_visit"] if summ["first_visit"] == summ["last_visit"] else f"{summ['first_visit']}-{summ['last_visit']}"
        parts.append(span)
    light = " · ".join(summ["light"]) if summ["light"] else ""
    embed = {"title": f"🐦 Nest box · {d.strftime('%a %-d %b')}", "url": PAGE_URL,
             "description": " · ".join(parts) + (f"\nLight: {light}" if light else ""),
             "color": 0x3B8ED0}
    files = []
    if best_jpg:
        files.append(best_jpg); embed["thumbnail"] = {"url": f"attachment://{os.path.basename(best_jpg)}"}
    if acto_jpg:
        files.append(acto_jpg); embed["image"] = {"url": f"attachment://{os.path.basename(acto_jpg)}"}
    post({"embeds": [embed]}, files)


# ---------------------------------------------------------------- passes

def finish_day(conn, d):
    """Render a finished day; idempotent (skips if done)."""
    out = os.path.join(PUBLIC, "days", d.isoformat())
    if os.path.exists(os.path.join(out, "summary.json")):
        return None
    os.makedirs(out, exist_ok=True)
    eps, ir = episodes(conn, d), ir_minutes(d)
    frames = day_frames(d)
    summ = day_summary(d, eps, ir)
    summ["timelapse"] = timelapse(d, frames, os.path.join(out, "timelapse.mp4"))
    summ["nest"] = nest_frame(d, frames, ir, os.path.join(out, "nest.jpg"))
    summ["clips"] = []
    for i, e in enumerate(best_visits(eps)):
        if clip(e, os.path.join(out, f"clip-{i + 1}.mp4"), os.path.join(out, f"clip-{i + 1}.jpg"),
                poster=best_still(conn, e)):
            summ["clips"].append({"n": i + 1, "time": hhmm(e["start"]), "kind": e["kind"],
                                  "seconds": round(e["end"] - e["start"], 1)})
    write_json(os.path.join(out, "summary.json"), summ)
    log.info("day %s: %s", d, {k: summ[k] for k in ("visits", "inside", "timelapse", "nest")} | {"clips": len(summ["clips"])})
    return summ


def construction_film():
    nests = sorted(glob.glob(os.path.join(PUBLIC, "days", "*", "nest.jpg")))
    out = os.path.join(PUBLIC, "season-nest.mp4")
    if len(nests) < 2:
        return
    lst = out + ".txt"
    with open(lst, "w") as f:
        for n in nests:
            f.write(f"file '{n}'\nduration 0.5\n")
        f.write(f"file '{nests[-1]}'\n")
    ffmpeg("-f", "concat", "-safe", "0", "-i", lst, "-vf", "scale=-2:960,fps=12", "-c:v", "libx264",
           "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out + ".tmp.mp4")
    os.replace(out + ".tmp.mp4", out)
    os.remove(lst)


def latest_still(conn):
    row = conn.execute("SELECT extract(epoch from taken_at), path FROM stills WHERE mount = %s "
                       "ORDER BY taken_at DESC LIMIT 1", (C.MOUNT,)).fetchone()
    if row:
        img = cv2.imread(os.path.join(MOUNT_DIR, row[1]))
        if img is not None:
            write_jpg(os.path.join(PUBLIC, "latest.jpg"), portrait(img))
            return float(row[0])
    return None


def first_visit_notice(conn, today, eps):
    vis = [e for e in eps if e["kind"] in VISIT_KINDS]
    marker = os.path.join(STATE, f"first-visit-{today.isoformat()}")
    if not vis or os.path.exists(marker):
        return
    e = vis[0]
    files, img = [], best_still(conn, e)
    if img is not None:
        files = [os.path.join(STATE, "first-visit.jpg")]
        write_jpg(files[0], img)
    embed = {"title": f"🐦 First visit today · {hhmm(e['start'])}", "url": PAGE_URL, "color": 0x3B8ED0,
             "description": "Someone's at the nest box." if e["kind"] == "entrance" else "Something's moving inside."}
    if files:
        embed["image"] = {"url": "attachment://first-visit.jpg"}
    post({"embeds": [embed]}, files)
    os.makedirs(STATE, exist_ok=True)
    open(marker, "w").close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    nightly = "--nightly" in sys.argv
    if not nightly and "--live" not in sys.argv:
        sys.exit("usage: render --live|--nightly [--dry-run]")
    os.makedirs(PUBLIC, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    now = datetime.now(TZ)
    # Testing only: pretend it's another day (e.g. tomorrow, to finish today).
    today = date.fromisoformat(os.environ["BIRDBOX_TODAY"]) if os.environ.get("BIRDBOX_TODAY") else now.date()
    with pg() as conn:
        # Nightly: finished days, oldest first (a catch-up window, never before this mount).
        start = max(MOUNT_SINCE, today - timedelta(days=CATCHUP_DAYS))
        d, finished = (start, False) if nightly else (today, False)
        while d < today:
            summ = finish_day(conn, d)
            finished = finished or summ is not None
            if summ is not None and (summ["visits"] or summ["inside"]) and d >= today - timedelta(days=1):
                out = os.path.join(PUBLIC, "days", d.isoformat())
                best = os.path.join(out, "clip-1.jpg") if summ["clips"] else None
                rows = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(STATE, "rows", "*.json")))[-13:]]
                rows.append(actogram_row(d, episodes(conn, d), ir_minutes(d)))
                acto = os.path.join(STATE, "digest-actogram.jpg")
                actogram_png(rows[-14:], acto)
                digest(d, summ, best, acto)
            d += timedelta(days=1)
        if finished:
            construction_film()

        # Season actogram (all days of this mount; finished rows cached in state/rows).
        rows, d = [], MOUNT_SINCE
        os.makedirs(os.path.join(STATE, "rows"), exist_ok=True)
        while d <= today:
            cache = os.path.join(STATE, "rows", f"{d.isoformat()}.json")
            if d < today and os.path.exists(cache):
                row = json.load(open(cache))
            else:
                row = actogram_row(d, episodes(conn, d), ir_minutes(d))
                if d < today:
                    write_json(cache, row)
            rows.append(row)
            d += timedelta(days=1)
        write_json(os.path.join(PUBLIC, "season.json"), {"mount": C.MOUNT, "since": MOUNT_SINCE.isoformat(), "rows": rows})

        # Today, live.
        eps = episodes(conn, today)
        taken = latest_still(conn)
        vis = [e for e in eps if e["kind"] in VISIT_KINDS]
        week = sum(len(r["visits"]) for r in rows[-7:])
        write_json(os.path.join(PUBLIC, "today.json"), {
            "updated": now.isoformat(timespec="seconds"),
            "latest_still": datetime.fromtimestamp(taken, TZ).isoformat(timespec="seconds") if taken else None,
            "visits": sum(1 for e in vis if e["kind"] == "entrance"),
            "inside": sum(1 for e in vis if e["kind"] == "inside"),
            "first_visit": hhmm(vis[0]["start"]) if vis else None,
            "last_visit": hhmm(vis[-1]["start"]) if vis else None,
            "visits_7d": week,
        })
        days = sorted((os.path.basename(p) for p in glob.glob(os.path.join(PUBLIC, "days", "*"))
                       if os.path.exists(os.path.join(p, "summary.json"))), reverse=True)
        write_json(os.path.join(PUBLIC, "days.json"), {"days": days,
                                                       "season_nest": os.path.exists(os.path.join(PUBLIC, "season-nest.mp4"))})
        if not nightly:
            first_visit_notice(conn, today, eps)


if __name__ == "__main__":
    main()
