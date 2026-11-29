"""Group per-frame measurements into episodes and classify them.

An episode starts when any region's activity crosses START and ends after QUIET_SECONDS
with every region below QUIET. Kinds:
  box      the whole picture changed: walls lit up, a brightness jump, or a colour/IR
           switch (lid opened, dawn/dusk). Never a visit.
  entrance activity led by the entrance hole: a visit (direction is decided later, from
           occupancy).
  inside   led by the floor, with the hole quiet: movement inside the box.
"""
from dataclasses import dataclass, field

REGIONS = ("entrance", "floor", "walls")
START = 0.05
QUIET = 0.02
QUIET_SECONDS = 2.0
BOX_WALLS = 0.10        # walls this active means the whole box changed
BOX_BRIGHTNESS = 0.35   # relative brightness jump: big jumps only; a bird in the hole dims the box ~15% by day (it blocks the light source)
IR_SATURATION = 8.0     # mean saturation below this: camera is in IR mode
MIN_SECONDS = 0.5       # shorter blips are dropped (camera settling, codec noise)

# All thresholds are provisional: set from one indoor hand test (2026-11-29). Retune on
# labelled real footage before trusting counts.


@dataclass
class Episode:
    start: float
    end: float = 0.0
    peak: dict = field(default_factory=lambda: {r: 0.0 for r in REGIONS})
    first: str = ""          # region that crossed START first
    brightness: list = field(default_factory=list)
    ir: set = field(default_factory=set)
    kind: str = ""

    def classify(self):
        b = self.brightness
        jump = (max(b) - min(b)) / max(min(b), 1.0) if b else 0.0
        if self.peak["walls"] >= BOX_WALLS or jump >= BOX_BRIGHTNESS or len(self.ir) > 1:
            self.kind = "box"
        elif self.first == "entrance" or self.peak["entrance"] >= self.peak["floor"]:
            self.kind = "entrance"
        else:
            self.kind = "inside"
        return self


class EpisodeDetector:
    def __init__(self):
        self.cur = None
        self.last_active = 0.0

    def feed(self, t, m):
        """t: seconds, m: measurement dict. Returns a finished Episode or None."""
        if "entrance" not in m:  # first frame has no diff yet
            return None
        active = [r for r in REGIONS if m[r] >= START]
        if self.cur is None:
            if not active:
                return None
            self.cur = Episode(start=t, first=max(active, key=lambda r: m[r]))
        e = self.cur
        for r in REGIONS:
            e.peak[r] = max(e.peak[r], m[r])
        e.brightness.append(m["brightness"])
        e.ir.add(m["saturation"] < IR_SATURATION)
        if any(m[r] >= QUIET for r in REGIONS):
            self.last_active = t
        if t - self.last_active >= QUIET_SECONDS:
            e.end = self.last_active
            self.cur = None
            if e.end - e.start < MIN_SECONDS:
                return None
            return e.classify()
        return None
