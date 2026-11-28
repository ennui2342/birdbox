# Bird box: design notes

Living design doc for the nest box camera project. Started 2026-11-28 while the camera was
still being tested indoors. Sections marked **DRAFT** are still under discussion.

## Hardware and current setup (done)

- **Camera:** Green Feathers 3rd-gen wired PoE bird box camera (GFIP3), Tuya/Anyka based.
  `192.168.0.212`, DHCP-reserved on the router. Mounted in the roof looking down: entrance
  hole top centre, floor in the middle of the frame.
- **Streams:** RTSP on port **8554** (not 554 as Green Feathers' docs say).
  `/stream0` 1920x1080 25fps H.264, `/stream1` 640x360 25fps; both carry **8 kHz G.711 mono**
  audio. The camera's RTSP server ignores credentials entirely.
- **Security:** telnet (23) and FTP (21) open, `anyka login`, Tuya cloud on 6668. LAN only;
  never port-forward. Consider an IoT VLAN / blocking its internet (kills the Tuya app).
- **On-screen logo + timestamp: turned OFF in the Green Feathers app.** They caused constant
  motion. If a reset brings them back, turn them off again rather than masking.
- **Frigate** (on the Mac Studio, `~/projects/frigate`, see its CLAUDE.md): camera `birdbox`,
  go2rtc restreams `birdbox` / `birdbox_sub`, detect on the 360p stream at 5 fps, motion-only
  recording of 1080p + audio (14 d), alerts/detections/snapshots 30 d, rough `entrance` and
  `floor` zones (**redraw once hung**, from a pinned day frame and a night IR frame).
- **The stock detector can't see nest box birds** (2026-11-28 composite test: 0/10 real
  top-down blue tit nests at floor scale reached even 0.5 for `bird`). **Motion is the primary
  "something in the box" signal.** Fine-tuned model later, from this box's own frames.
- **Expect a motion burst at each IR/colour switch** (dawn and dusk), whole-frame, not a bird.

## Parked

- **Bird call ID**: tm `2c3c3cad`. The camera audio (8 kHz, inside a thick box) is no good for
  species ID; a 48 kHz garden mic on the WeeWX Pi + BirdNET-Go is the plan if wanted.
  Camera audio may still work as a crude "chicks begging" signal (loudness), see below.

## Outputs we want

1. **HA "bird box activity" sensor** (live) + daily visit count. Discord for **milestones
   only** (first roost, nest building starts, first egg, hatching, fledging), never per visit.
2. **Daily timelapse** from the 1-frame-a-minute sampler (not Frigate's motion clips, which
   leave gaps): the day's rhythm in about a minute.
3. **Seasonal timelapse(s)**, one frame per day:
   - **"Construction"**: the median of the day's daylight frames, which removes the birds and
     shows the nest building up;
   - **"Life"**: the day's busiest/best moment (female sitting, chicks growing).
4. **Actogram** (the keogram idea, transferred): one row per day, x = time of day, marks =
   activity, stacked over the season. A single day is a dull barcode; the stack shows the
   stages (building, laying, incubation, feeding, fledging), sunrise drift and feeding rate.
   Make it pictorial: tint by day/IR, and annotate the phase changes from the milestones.
5. **Best clip(s) of the day**: scored and picked automatically.
6. **Public "nest box today" page**, alongside zephyr.ecafe.org (same publictls pattern):
   actogram, daily + seasonal timelapses, best clips, current stage. **Stills and curated clips
   only, never the live stream** (the camera has no working auth).
7. **BTO Nesting Neighbours records**: daily egg/chick counts, stage codes, outcome.

Rejected: a raw slice keogram and a spatial activity heat map. The box is a static scene, so
both look the same every day and stop being interesting fast (Mark, 2026-11-28).

## Lessons carried over from allsky-meteors

- Decide **precision over recall** up front: surface good things, a doubtful one lost is no loss.
- **Labels file** for every reviewed verdict, keyed by time (not by detection id).
- **Injection test** to measure recall (worked well here already: the composite test).
- **Second-opinion gating**, **domain vetoes before scoring** (IR switch, spiders on the lens).
- **Pinned-reference masks/zones**, rebuilt after any rehang.
- **Keep raw data long enough to rescore** after changing a rule.
- **Health alerts become tm tasks** (camera offline / no frames), not just Discord.

## Architecture: DRAFT (see the 2026-11-28 discussion)

Layers, from raw stream to answers:

| Layer | What | Where | Notes |
|---|---|---|---|
| 0 Raw | Frigate motion clips (1080p + audio); sampler frames | Mac (Frigate); cluster (sampler) | |
| 1 Measure | per-frame region activity (entrance / floor / walls), brightness + IR state, audio loudness | sampler | deterministic, no ML |
| 2 Episodes | visits (entrance episodes, in/out by region order), occupancy bouts, overnight presence | sampler / analyser | |
| 3 Days | visits/day, first/last activity vs sunrise/sunset, longest absence, on-nest %, hourly profile | analyser | feeds actogram, HA, page |
| 4 Stages | rule-based stage + milestone **proposals** | analyser | human confirms |
| 5 Human | egg/chick counts from a chosen "nest check" frame; milestone confirmation | HA / page | → BTO record + labels |
| 6 Highlights | score clips/frames, pick best of the day | analyser | also builds a training set |

Open decisions: sampler location (cluster vs Mac), stream source (Frigate's go2rtc vs the
camera directly), storage (InfluxDB for series, SQLite/Postgres for episodes and labels, NFS
PV for frames), sampling rates.
