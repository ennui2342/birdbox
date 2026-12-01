"""Download Frigate's recorded segments for each case, one file per segment named by its
start time, so replay keeps true timing across the gaps (Frigate records motion only)."""
import json, os, sys, time, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

FRIGATE = os.environ.get("FRIGATE", "http://localhost:5001")
TZ = ZoneInfo("Europe/London")
here = os.path.dirname(os.path.abspath(__file__))
cases = json.load(open(os.path.join(here, "cases.json")))["cases"]
only = set(sys.argv[1:])
for c in cases:
    if only and c["name"] not in only:
        continue
    s, e = (int(datetime.strptime(c[k], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()) for k in ("start", "end"))
    segs = json.load(urllib.request.urlopen(f"{FRIGATE}/api/birdbox/recordings?after={s}&before={e}"))
    d = os.path.join(here, "clips", c["name"]); os.makedirs(d, exist_ok=True)
    for seg in segs:
        a, b = seg["start_time"], seg["end_time"]
        out = os.path.join(d, f"{a:.3f}.mp4")
        if not os.path.exists(out):
            urllib.request.urlretrieve(f"{FRIGATE}/api/birdbox/start/{a}/end/{b}/clip.mp4", out)
    print(c["name"], len(segs), "segments")
