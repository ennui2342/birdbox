"""Persistence: files on the data volume, per-second series to InfluxDB, episodes and
stills to Postgres. Every record carries the mount (camera position version)."""
import logging
import os
import time
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)


class Files:
    """Layout under DATA/mount-N/: stills/YYYY/MM/DD/HHMMSS-<kind>.jpg (1080p),
    minute/YYYY/MM/DD/HHMM.jpg (1080p portrait crop; 360p landscape before 2026-12-05),
    audio/YYYYMMDD-HHMMSS.opus."""
    def __init__(self, root, mount):
        self.root = os.path.join(root, f"mount-{mount}")
        os.makedirs(self.audio_dir, exist_ok=True)

    @property
    def audio_dir(self):
        return os.path.join(self.root, "audio")

    def _path(self, sub, t, name):
        lt = time.localtime(t)
        d = os.path.join(self.root, sub, time.strftime("%Y/%m/%d", lt))
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, time.strftime(name, lt))

    def still(self, t, kind, jpg):
        p = self._path("stills", t, f"%H%M%S-{kind}.jpg")
        with open(p, "wb") as f:
            f.write(jpg)
        return os.path.relpath(p, self.root)

    def minute(self, t, jpg):
        with open(self._path("minute", t, "%H%M.jpg"), "wb") as f:
            f.write(jpg)


class Influx:
    """Batches line-protocol points and writes them every few seconds. InfluxDB 1.8, no auth.
    The database is created with infinite retention on start (idempotent)."""
    def __init__(self, url, db, mount):
        self.url, self.db, self.mount, self.lines = url, db, mount, []
        self.failures = 0
        if url:
            self._post("/query", {"q": f'CREATE DATABASE "{db}" WITH DURATION INF'})

    def _post(self, path, params, body=None):
        req = urllib.request.Request(f"{self.url}{path}?{urllib.parse.urlencode(params)}",
                                     data=body or b"", method="POST")
        urllib.request.urlopen(req, timeout=10).read()

    def point(self, measurement, t, **fields):
        if not self.url:
            return
        f = ",".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={int(v)}i"
                     for k, v in fields.items() if v is not None)
        self.lines.append(f"{measurement},mount={self.mount} {f} {int(t * 1e9)}")

    def flush(self):
        if not self.lines:
            return
        body, self.lines = "\n".join(self.lines).encode(), []
        try:
            self._post("/write", {"db": self.db}, body)
            self.failures = 0
        except Exception as e:
            self.failures += 1
            log.warning("influx write failed (%d in a row): %s", self.failures, e)
            if self.failures >= 30:
                raise


SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
  id bigserial PRIMARY KEY,
  mount int NOT NULL,
  started_at timestamptz NOT NULL,
  ended_at timestamptz NOT NULL,
  kind text NOT NULL,              -- entrance | inside | box
  first_region text NOT NULL,
  peak_entrance real, peak_floor real, peak_walls real,
  ir boolean,                      -- camera was in IR mode
  detector_version text NOT NULL
);
CREATE INDEX IF NOT EXISTS episodes_started ON episodes (started_at);
CREATE TABLE IF NOT EXISTS stills (
  id bigserial PRIMARY KEY,
  mount int NOT NULL,
  taken_at timestamptz NOT NULL,
  kind text NOT NULL,              -- scheduled | visit
  episode_id bigint REFERENCES episodes(id),
  path text NOT NULL               -- relative to DATA/mount-N
);
CREATE INDEX IF NOT EXISTS stills_taken ON stills (taken_at);
-- Human verdicts and counts. Anything a label references is kept forever.
CREATE TABLE IF NOT EXISTS labels (
  id bigserial PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT now(),
  episode_id bigint REFERENCES episodes(id),
  still_id bigint REFERENCES stills(id),
  label text NOT NULL,             -- e.g. visit-real, visit-false, eggs, chicks, milestone:<name>
  value numeric,
  note text
);
"""


# Episodes a person has labelled false (rain on the floor, a hand at the roof) are kept as
# training data but left out of counts, the page, the digest and milestones.
NOT_FALSE = ("NOT EXISTS (SELECT 1 FROM labels l WHERE l.episode_id = episodes.id "
             "AND l.label = 'visit-false')")


class Postgres:
    def __init__(self, dsn, mount):
        self.mount, self.conn = mount, None
        if dsn:
            import psycopg
            self.conn = psycopg.connect(dsn, autocommit=True)
            self.conn.execute(SCHEMA)

    def episode(self, e, version):
        if not self.conn:
            return None
        return self.conn.execute(
            """INSERT INTO episodes (mount, started_at, ended_at, kind, first_region,
                 peak_entrance, peak_floor, peak_walls, ir, detector_version)
               VALUES (%s, to_timestamp(%s), to_timestamp(%s), %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (self.mount, e.start, e.end, e.kind, e.first, e.peak["entrance"], e.peak["floor"],
             e.peak["walls"], True in e.ir and False not in e.ir, version)).fetchone()[0]

    def still(self, t, kind, path, episode_id=None):
        if self.conn:
            self.conn.execute(
                "INSERT INTO stills (mount, taken_at, kind, episode_id, path) "
                "VALUES (%s, to_timestamp(%s), %s, %s, %s)",
                (self.mount, t, kind, episode_id, path))

    def visits_today(self, tz):
        if not self.conn:
            return 0
        return self.conn.execute(
            "SELECT count(*) FROM episodes WHERE kind = 'entrance' AND mount = %s "
            f"AND {NOT_FALSE} AND (started_at AT TIME ZONE %s)::date = (now() AT TIME ZONE %s)::date",
            (self.mount, tz, tz)).fetchone()[0]
