# birdbox

Watching a nest box camera through a breeding season and telling its story:
visits, roosting, nest building, incubation, hatching, fledging.

- `DESIGN.md`: the design (outputs, decisions, data retention, architecture).
- `watcher/`: the always-on process. Reads the camera's streams from a
  [Frigate](https://frigate.video) go2rtc restream and, with plain frame
  differencing (no ML), measures activity per region (entrance hole, floor,
  walls), groups it into episodes (`entrance` visits, `inside` movement, `box`
  events such as the lid opening or the camera's day/IR switch), and captures
  1080p stills around each episode plus on a schedule, a 360p frame a minute,
  and continuous audio. Writes per-second series to InfluxDB, episodes, stills
  and labels to Postgres, and live state to MQTT with Home Assistant discovery.
  Exits non-zero if a stream stalls, so a missing camera never looks like an
  empty box.

Why no object detection: Frigate's stock model scores real top-down nest box
birds near zero (see `DESIGN.md`). The watcher keeps the data needed to train a
box-specific model later.

## Watcher

Configured by environment (see `watcher/birdbox_watcher/config.py`):
`BIRDBOX_SUB`, `BIRDBOX_MAIN` (stream URLs), `BIRDBOX_REGIONS` (normalised
polygons for `entrance` and `floor`; `walls` is the rest), `BIRDBOX_MOUNT`
(camera position version, bump on every rehang), `BIRDBOX_DATA`,
`INFLUX_URL`, `PG_DSN`, `MQTT_HOST`.

```
cd watcher
python -m pytest -q tests                                  # unit tests
python -m birdbox_watcher.replay clip.mp4                  # episodes found in a recording
python -m birdbox_watcher.main                             # run
```

Images: `ghcr.io/ennui2342/birdbox-watcher:1.YYYYMMDD.RUN` (arm64), built on
push to main, and rebuilt with no layer cache every Wednesday at 12:35 UK time
(same code, current Debian security fixes).

MIT licence.
