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
6. **Public "nest box today" page: a tab on zephyr.ecafe.org** next to the all-sky camera, not
   a separate site (Mark, 2026-12-01): actogram, daily + seasonal timelapses, **best clips
   (video, included: copied from Frigate by the cluster, served from the NAS)**, current stage.
   **Curated outputs only, never the live stream or the raw archive** (the camera has no working
   auth; raw stills can include people at nest checks). Likely shape: a small read-only web
   server in the `birdbox` namespace serving only the renderer's public output directory, and
   zephyr's public IngressRoute routing a `/nestbox/` prefix to it (cross-namespace is already
   allowed), GET/HEAD only, same as the all-sky allowlist; the landing page
   (`allsky/zephyr-site/`, master copy `~/projects/allsky/zephyr-site/`) gains the tab. Keeps
   the allsky pod untouched.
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

## Decisions (2026-11-28)

- **Story of the season** is the organising idea: every visit to the page shows the current
  stage and the season's timeline so far. **Season wrap-up** at the end (full actogram,
  construction + life films, key dates, totals, BTO record), frozen and **archived per year**;
  compare seasons (e.g. first-egg dates) over the years.
- **Watcher on the cluster** (a Pi 4 should cope; add a Pi if load grows). **Stream from
  Frigate's go2rtc**, not the camera: Frigate is the camera hub (no point-to-point camera
  connections; maybe a dedicated Frigate box later). Record the dependency in the k8s CLAUDE.md.
  The watcher must **fail loud** if the stream is gone (health alert + tm task): "no frames"
  must never look like "empty box".
- **Storage:** **Postgres** (the per-app Postgres 18 + static Retain PV pattern, as opsimath and
  mg-reporting) is the source of truth for visits, days, milestones, counts, labels, clip scores
  and the season archive index. **InfluxDB** only for the dense measurement series (Grafana).
  **Not SQLite on NFS** (startup hangs from stranded NFS locks, seen 2026-09).
- **Visualisation, two audiences:** the **public page** tells the story; a **Grafana dashboard**
  is the long-term instrument panel, including correlations with existing data (WeeWX weather,
  solar): e.g. feeding visits/hour against rain and temperature.
- **HA via MQTT** with discovery (keeps the feed open to other consumers). Add the nest box to
  the home dashboard's **cameras tab** (next to the doorbell and allsky): live view, activity
  now, visits today, current stage.
- **Discord `#birdbox`** = the river of news: daily digest (actogram row, visits, stage, best
  still/clip), confirmed milestones, a light capped photo stream. Incoming **webhook**, not a
  bot (created 2026-11-29, webhook "birdbox", channel `1576549704278212718`; URL in the gitignored
  `.env` as `DISCORD_WEBHOOK`, goes to the cluster as a SOPS secret; it is also the GitHub CI
  secret, so build messages land in `#birdbox`). Flux apply events and **health → `#homelab` +
  tm task** (cluster convention). **Phone push: milestones only.**
- **Portrait for people, landscape for machines** (2026-11-29). The camera is a standard 16:9
  module, but the hole and the whole floor fit in a **centred 9:16 crop of the 1080p frame
  (608x1080, x offset 656)**. Timelapses, clips, Discord stills, the public page and the HA
  phone card are portrait crops; Frigate and the watcher measure on the full landscape frame.
  Re-check the crop window with the zones after any rehang.
- **Egg/chick counts:** human this season, but **every count is a training/eval label**. Hard
  because tits cover eggs with lining, clutches of 8-12 stack in a deep cup, chicks pile up,
  and IR contrast is low, so one frame often under-counts. Train a counter on the labelled
  frames; promote it to "first guess, human confirms" once it agrees with the human counts.

## Data retention: capture for future models from day one

Rules: **anything a label, milestone or highlight references is kept forever**, and **sample
unconditionally as well as on triggers** (a training set built only from rule hits inherits
the rules' blind spots). Tag every record with a **mount epoch** (camera position version).

| What | When | Kept | Size (est.) |
|---|---|---|---|
| Measurement series (region activity, brightness, audio loudness) | continuous | forever (InfluxDB) | tiny |
| 1080p stills before/during/after each visit (go2rtc frame API) | per visit | forever | ~0.4 GB/day at peak |
| 1080p stills on a fixed schedule (unbiased, incl. empty box) | every 5 min | forever | ~85 MB/day |
| Continuous camera audio, Opus 8 kHz | continuous | forever | ~170 MB/day |
| 360p frame a minute (timelapses) | every minute | forever | ~60 MB/day |
| Frigate motion clips, 1080p + audio | on motion | whole season (Mac SSD) | GBs/day at peak |
| Human counts / confirmations / verdicts, with frame references | on entry | forever (Postgres) | tiny |

About 50-80 GB per season on the NAS plus clips on the Mac. **NAS was 87% full (479 GB free)
on 2026-11-28**: fine for one season; before a second, either archive to the Mac SSD (2.1 TB
free) or add NAS capacity.

## Architecture: DRAFT

Layers, from raw stream to answers:

| Layer | What | Where | Notes |
|---|---|---|---|
| 0 Raw | Frigate motion clips (1080p + audio); watcher frames + audio | Mac (Frigate); cluster (watcher) | |
| 1 Measure | continuous 360p at a few fps: region activity (entrance / floor / walls), brightness + IR state, audio loudness | watcher | deterministic, no ML; visits last seconds, so a frame a minute is not enough |
| 2 Episodes | visits (entrance bursts; hole darkens by day, brightens by night), direction from region order, occupancy bouts, overnight presence | watcher | |
| 3 Days | visits/day, first/last activity vs sunrise/sunset, longest absence, share of day occupied, hourly profile | analyser | = actogram row, HA sensors, page numbers |
| 4 Stages | rule-based **proposals**: building (daytime bursts + bird-free daily median changing), laying/incubation (overnight presence, long sits), hatching (visit rate jump + rising audio loudness from begging), fledging (high activity then silence) | analyser | human confirms with one tap; confirmations are labels |
| 5 Human | egg/chick counts from a "nest check" frame (1080p still just after a departure, eggs uncovered); milestone confirmation | HA / page | → BTO record (entered by hand) + labels |
| 6 Highlights | score clips/frames (activity at entrance + floor, duration, daylight, sharpness), top few per day | analyser | also builds the training set |

**Sequencing:** build layers 1-2 first and run them through the winter (roosting) to tune on
real data before the breeding season (tits usually start late March / April).

## Possible improvement: portrait mount + longer lens (after a season, if needed)

Camera: 44x44x33 mm cube, 2.8 mm board lens, 92° FOV (Green Feathers specs); no teardown
found for this model, but Anyka-based modules usually have a standard M12 board lens.
**Rotating the cube 90° alone adds no nest detail** (same lens and distance, same pixels on the
nest, just more front/back wall, and the stream arrives sideways, so Frigate would need a
continuous 1080p re-encode). The gain comes from **rotation + a longer lens (e.g. 3.6 mm,
~75°)** so the box's long axis fills the 1920 px dimension: ~1.3x detail on the nest. Costs:
refocusing at ~15-20 cm, keeping the IR-cut filter working, resealing, warranty. **Only if a
season's data shows egg/chick counts are resolution-limited.** Do it after fledging, and treat it
as a new mount epoch.

## Status

- **2026-11-29: watcher v0 deployed** (`1.20261129.1`) on the cluster (namespace `birdbox`, k8s
  repo `birdbox/`). Measured ~0.4 cores / 220 MB on a Pi 4 (k8s-1), close to the 0.4-0.6
  modelled; request 500m, soft-avoids k8s-2 (Syncthing load). HA entities:
  `binary_sensor.bird_box_activity`, `sensor.bird_box_visits_today`, `sensor.bird_box_last_visit`.
  Box still indoors: regions are mount 1 (indoor test frame).
- **2026-11-29: HA card added** (Security view of the 101-elizabeth-way dashboard: `camera.birdbox`
  portrait 9:16 + status card; backup of the previous dashboard in `.ha-backups/`, gitignored).
- **2026-11-30: indoor soak review (25 h, mount 1).** Capture is solid: no restarts, every hour
  3600 activity + audio points, a still every 5 min, a frame a minute, hourly audio, ~190 MB/day
  indoors, memory flat (~240 MB), CPU 0.33 cores, HA `visits_today` reset at 00:00, entities go
  unavailable during a rollout (last-will works). **Visit detection is not yet trustworthy: all
  13 `entrance` episodes were false, all lighting** (dusk auto-exposure steps; the camera trying
  day mode and reverting; midday light flapping colour/IR 5x in 13 min). The hole is the brightest
  region, so it reacts most. Labelled `visit-false` in Postgres. Fix: a lighting veto (ignore
  clipped pixels; entrance episodes near a box episode or an IR flip become lighting), evaluated
  by replaying Frigate's clips of these episodes plus the true finger visits.
  The camera's audio has a noise gate (75% of seconds are exact digital silence); quiet sounds
  such as faint chicks may be gated before the watcher hears them.
- **2026-12-01: hung outside = mount 2.** Day frame pinned 11:56, regions redrawn (floor octagon
  avoids the four corner gaps that let outside light in), `BIRDBOX_MOUNT=2`, Frigate zones matched
  and birdbox clip/snapshot retention set to 240 days. The move's 53-min outage crash-looped the
  watcher as designed and health-monitor filed tm `2e1f8c0b` (fail-loud verified end to end).
  Night (IR) frame still to pin after dark.
- **2026-12-01: lighting fix.** Evaluation set `eval/cases.json` (Frigate segments replayed at
  true times by `python -m birdbox_watcher.evaluate`): 6 real finger visits, 3 lighting clusters.
  Old detector: 5-6/6 found, 11 false. Signals tried: exposure jump size (rejected: a bird
  dims the box by day, so it would reject real birds), saturated pixels and darker/brighter
  (no separation). Kept, each for a physical reason: **sustained movement** (an animal moves
  >= 0.8 s, an exposure step is one frame), **IR switch window** (+/-10 s, the camera ramps
  exposure around a switch), **unsettled light** (2+ switches in the previous 10 min). New kind
  `lighting`. Result: **6/6 kept, 0 false.** Indoor cases only: add outdoor ones as they come.
- **2026-12-05: first birds + 3.5-day outdoor review.** Blue tits peeking at the hole 09:24-09:32
  (head at the rim, never entering). Detector `.7`: 8 visits counted, all real; 3 real peeks
  (0.6-1.6 s) rejected as `lighting` by MIN_RUN=4; zero false visits in 3.5 outdoor days. Fix:
  MIN_RUN 3 (0.6 s) plus **brightness-jump events** (overall brightness x2.5 within 1 s = the IR
  LEDs toggling, treated like an IR switch), which keeps the indoor "camera tried day mode"
  blackout rejected. Eval with the new `peeks` case: **17/17 real visits, 0 false.** Labels:
  13 visit-false, 8 visit-real, 3 visit-missed. Outdoors the camera switches exactly twice a day
  (dawn 07:39-07:45, dusk 15:50-16:03), no flapping. Continuity: 92/92 full hours; one stream
  blip (2 Dec 22:38, cause unknown, self-healed in 17 s). Storage: NAS ~215 MB/day (audio ~120),
  Frigate ~16 MB/day on quiet days. Memory 200-235 MB flat, CPU 0.32.
- **2026-12-14: prompt notifications (Mark: Discord should replace the app's notifications).**
  The watcher posts to `#birdbox` itself (notify.py), ~15-30 s after a visit: **one message per
  bout** (visits <= 15 min apart), **edited as the bout goes on** (count, span, "went in", and the
  picture swapped for a better frame). Frames scored by how much of the picture is bird vs the
  empty box just before, floor weighted x3, blur penalised; a bout where a bird went in shows a
  strip (arriving, best inside, leaving). **"Went in"** = floor peak >= 0.35 (bird inside 0.66,
  peeks 0.00, a dangling finger 0.28): on the page, the chart (blue) and the digest.
  **Milestones** post separately (first bird inside, per mount). Every bout posts for now
  (winter prospecting = about one bout a day); tighten if noisy. Hourly cap 6 new messages.
  A fly crawling over the hole rim never even starts an episode (1% of pixels vs 5%).
- **2026-12-14: image enhancement (the camera's quality is firmware-locked).** The GFIP3's
  encoder is fixed at H.264 quality 7/100, ~650 kbit/s: no app/ONVIF/VMS path changes it (VMS is
  older-gen only; ONVIF writes are ignored), and the only real fix is OpenIPC firmware (chip is
  AK3918EV200, "DONE" in OpenIPC) which we won't flash on the live outdoor camera (brick + IR
  night-vision risk). So we enhance on OUR side: `enhance.py` (NLM denoise on luma + CLAHE +
  unsharp; IR frames go greyscale) for stills, and ffmpeg `hqdn3d,unsharp` for the timelapse/clip
  videos. **Presentation only** (page stills, Discord pictures, timelapses, clips); the archive
  stills/minute frames stay RAW as training data.
  **AI super-resolution tested 2026-12-14** (Real-ESRGAN ncnn-vulkan, `realesrgan-x4plus`, natively
  on the Mac GPU, 2.5-4.3 s per crop) on a grainy IR frame and a moving blue tit: it removes
  compression blocks but recovers no real detail (motion blur + q7 discarded it), and alone is
  barely distinguishable from the original. ESRGAN + our contrast/sharpen is only marginally
  better than classical alone. A denoised live stream for the lounge TV (Frigate go2rtc
  `birdbox_clean`, real-time x264 re-encode on the Mac) played briefly on the Chromecast, then kept
  buffering, so the TV went back to the raw stream the same day (tm `2042d9b9`); cause not
  investigated, stream left in place unused. **Decision: classical only** (it gives most of the benefit, runs on
  the Pi); not worth shipping frames to the Mac for ~10% more. Revisit for a "photo of the day"
  with a newer (diffusion-based) restoration model, or once better source footage exists. Also: a strong email to Green Feathers asking
  them to stop crippling the non-app stream.
- **2026-12-20: rain in the box, roof felted.** On 19 Dec 21:43-22:03 (IR) raindrops coming
  through the roof spotted the floor: 2 `inside` + 7 `lighting` episodes. Mark fitted felt over
  the roof on 20 Dec at 12:28, which made 3 more (one counted as a hole visit). All 12 are labelled
  `visit-false` in Postgres, and from now on **episodes labelled `visit-false` are left out** of the
  HA visit count, the page, the digest and the first-inside milestone (the rows stay as training
  data). To drop a false detection: insert a `visit-false` label for its episode.
- **Build order (agreed 2026-12-01):** detector proven on 2-3 outdoor days -> daily renderer on
  the cluster (timelapse, actogram row + season actogram, daily nest frame, best moments/clips,
  all to the NAS) -> `#birdbox` daily digest + Grafana dashboard -> public zephyr tab in January,
  with stage proposals before nest building (~March).
- **Next:** indoor soak review (2026-11-30); when the box is hung: bump `BIRDBOX_MOUNT`, redraw regions and
  Frigate zones from pinned day + IR frames, set Frigate's birdbox clip retention to the season.
  Later: Discord digest (`#birdbox`), Grafana dashboard, public page + actogram, stage proposals.
