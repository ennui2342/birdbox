"""Group per-frame measurements into episodes and classify them.

An episode starts when any region's activity crosses START and ends after QUIET_SECONDS
with every region below QUIET. Kinds:
  box       the whole picture changed: walls lit up, or a colour/IR switch inside the
            episode (lid opened, dawn/dusk). Never a visit. Brightness is NOT a box signal:
            by day the entrance hole is the light source, so a bird in it dims the box by
            15-35% (tested).
  entrance  a visit: activity led by the entrance hole, with sustained movement there.
  lighting  entrance-led but not a visit: no sustained movement (an auto-exposure step
            changes the bright hole for a single frame; an animal moves for 0.8 s or more),
            or within IR_WINDOW seconds of a colour/IR switch or a brightness jump (the camera
            ramps exposure around a switch; its IR LEDs toggling blacks the box out), or while the light is unsettled: FLAP_SWITCHES or more switches
            in the previous FLAP_SECONDS (light at the camera's threshold, it flaps between
            colour and IR). Kept, never counted.
  inside    led by the floor, with the hole quiet: movement inside the box.

Lighting rules from the 2026-12-01 evaluation (eval/cases.json): 6/6 finger visits kept,
the indoor soak's false visits rejected. All thresholds are provisional: retune on
labelled outdoor footage.

Episodes are released DELAY seconds after they end, so an IR switch just after an entrance
episode can still veto it.
"""
from dataclasses import dataclass, field

REGIONS = ("entrance", "floor", "walls")
START = 0.05
QUIET = 0.02
QUIET_SECONDS = 2.0
MIN_SECONDS = 0.4       # shorter blips are dropped (camera settling, codec noise); = a MIN_RUN of 3 frames
BOX_WALLS = 0.10        # walls this active means the whole box changed
IR_ON, IR_OFF = 8.0, 12.0   # saturation hysteresis: below IR_ON = IR mode, above IR_OFF = colour
MIN_RUN = 3             # consecutive frames of entrance activity a visit needs (0.6 s at 5 fps):
                        # real blue tit peeks at the rim can be that short (2026-12-05)
JUMP = 2.5              # overall brightness changing by this factor within JUMP_SECONDS is a
JUMP_SECONDS = 1.0      # lighting event like an IR switch (the camera's IR LEDs toggling: the
                        # box goes black). A bird in the hole dims the box ~35% at most.
IR_WINDOW = 10.0        # seconds either side of a colour/IR switch in which entrance = lighting
FLAP_SWITCHES, FLAP_SECONDS = 2, 600   # this many switches in this long before = unsettled light
DELAY = IR_WINDOW + 1.0


# A visit "went in" when the floor shows real activity, not just the hole: 2026-12-14 a blue
# tit inside reached 0.66 on the floor; every peek so far 0.00; a finger dangling in through
# the hole (indoor tests) up to 0.28. Provisional, like the other thresholds.
WENT_IN_FLOOR = 0.35


def went_in(kind, peak_floor):
    """A visit where the bird came inside the box, not just to the hole."""
    return kind == "inside" or (kind == "entrance" and (peak_floor or 0.0) >= WENT_IN_FLOOR)


@dataclass
class Episode:
    start: float
    end: float = 0.0
    peak: dict = field(default_factory=lambda: {r: 0.0 for r in REGIONS})
    first: str = ""          # region that crossed START first
    brightness: list = field(default_factory=list)
    ir: set = field(default_factory=set)
    run: int = 0             # current run of frames with entrance activity
    longest_run: int = 0
    kind: str = ""

    def classify(self, ir_switches=(), jumps=()):
        if self.peak["walls"] >= BOX_WALLS or len(self.ir) > 1:
            self.kind = "box"
        elif self.first == "entrance" or self.peak["entrance"] >= self.peak["floor"]:
            near_switch = any(self.start - IR_WINDOW <= s <= self.end + IR_WINDOW
                              for s in (*ir_switches, *jumps))
            unsettled = sum(1 for s in ir_switches if self.start - FLAP_SECONDS <= s <= self.start) >= FLAP_SWITCHES
            self.kind = "lighting" if self.longest_run < MIN_RUN or near_switch or unsettled else "entrance"
        else:
            self.kind = "inside"
        return self


class EpisodeDetector:
    def __init__(self):
        self.cur = None
        self.last_active = 0.0
        self.ir_state = None
        self.ir_switches = []    # times the camera switched colour <-> IR
        self.jumps = []          # times of sudden whole-picture brightness jumps
        self.held = []           # finished episodes waiting DELAY before release

    def _ir(self, t, saturation):
        state = self.ir_state
        if state is None:
            self.ir_state = saturation < IR_ON
        elif not state and saturation < IR_ON:
            self.ir_state = True
        elif state and saturation > IR_OFF:
            self.ir_state = False
        if state is not None and self.ir_state != state:
            self.ir_switches.append(t)
        self.ir_switches = [s for s in self.ir_switches if s > t - 3600]

    def _jump(self, t, brightness):
        """Record sudden whole-picture brightness jumps (IR LEDs toggling) as lighting events."""
        self.recent = [(a, b) for a, b in getattr(self, "recent", []) if a >= t - JUMP_SECONDS]
        if self.recent:
            lo = min(b for _, b in self.recent) + 1.0
            hi = max(b for _, b in self.recent) + 1.0
            b = brightness + 1.0
            if (b / lo >= JUMP or hi / b >= JUMP) and (not self.jumps or t - self.jumps[-1] > JUMP_SECONDS):
                self.jumps.append(t)
        self.recent.append((t, brightness))
        self.jumps = [s for s in self.jumps if s > t - 3600]

    def feed(self, t, m):
        """t: seconds, m: measurement dict. Returns finished episodes ready for release."""
        out = []
        if "entrance" in m:  # first frame has no diff yet
            self._ir(t, m["saturation"])
            self._jump(t, m["brightness"])
            self._episode(t, m)
        for e in [e for e in self.held if t >= e.end + DELAY]:
            self.held.remove(e)
            out.append(e.classify(self.ir_switches, self.jumps))
        return out

    def flush(self):
        """Release everything (end of a replay)."""
        if self.cur is not None and self.last_active - self.cur.start >= MIN_SECONDS - 1e-6:
            self.cur.end = self.last_active
            self.held.append(self.cur)
        self.cur = None
        out = [e.classify(self.ir_switches, self.jumps) for e in self.held]
        self.held = []
        return out

    def _episode(self, t, m):
        active = [r for r in REGIONS if m[r] >= START]
        if self.cur is None:
            if not active:
                return
            self.cur = Episode(start=t, first=max(active, key=lambda r: m[r]))
            self.last_active = t
        e = self.cur
        for r in REGIONS:
            e.peak[r] = max(e.peak[r], m[r])
        e.brightness.append(m["brightness"])
        e.ir.add(m["saturation"] < IR_ON)
        e.run = e.run + 1 if m["entrance"] >= START else 0
        e.longest_run = max(e.longest_run, e.run)
        if any(m[r] >= QUIET for r in REGIONS):
            self.last_active = t
        if t - self.last_active >= QUIET_SECONDS:
            e.end = self.last_active
            self.cur = None
            if e.end - e.start >= MIN_SECONDS - 1e-6:   # float frame times
                self.held.append(e)
