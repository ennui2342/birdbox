# Hanging (or rehanging) the box

Any move, rehang, or rotation of the camera changes the geometry, so it starts a new **mount**
(camera position version). Everything the watcher records carries the mount number, so data from
different positions is never mixed by accident. Mount 1 = indoors on the bench (2026-11-28/29).

## Before moving

- [ ] Indoor soak reviewed (a day of mount-1 data looks right: no false visits, a `box` episode at
      each lighting change, stills/minute frames/audio continuous, no pod restarts).

## On the day

1. **Hang the box.** Check the camera still has PoE and the stream is up (Frigate UI, `birdbox`).
2. **Pin a daylight reference frame** (any time in good daylight, box closed, nothing inside):
   ```sh
   N=2   # the new mount number
   mkdir -p mounts/mount-$N
   ffmpeg -rtsp_transport tcp -i rtsp://localhost:8554/birdbox -frames:v 1 mounts/mount-$N/day.jpg
   ```
   (Run on the Mac Studio: Frigate's go2rtc. From elsewhere use `192.168.0.100`.)
3. **Pin a night (IR) reference frame** the same way after dark: `mounts/mount-$N/night.jpg`.
4. **Redraw the regions** from both frames (with Claude: "redraw the birdbox regions for mount N").
   They go in two places, kept identical:
   - k8s repo `birdbox/regions.json` (the watcher), and
   - Frigate `~/projects/frigate/config/config.yml`, camera `birdbox`, zones `entrance` / `floor`.
   Check the portrait crop window (centred 608x1080 of the 1080p frame) still holds the hole and
   the whole floor; record any change in DESIGN.md.
5. **Bump the mount** in the k8s repo, `birdbox/watcher-deployment.yaml`: `BIRDBOX_MOUNT` = N.
   Commit regions + mount together; push (Flux rolls the watcher).
6. **Frigate: season retention for the box.** In `config.yml`, camera `birdbox`: `record.motion.days`
   from 14 to **240** (covers Feb-Sep), alerts/detections retain 240, snapshots 240. Validate
   (`--validate-config`, see the frigate repo's CLAUDE.md), restart, commit. Clips stay on the Mac SSD.
7. **Check:** an `entrance` episode for a finger at the hole (then delete it, or label it
   `visit-false`), HA entities updating, watcher on the new mount (`kubectl logs -n birdbox
   deploy/birdbox-watcher | head -1`).

## Why both frames

The camera switches between colour (daylight through the hole) and IR (its own LEDs) at dawn and
dusk. The two look very different, and regions or masks that work on one can fail on the other
(allsky-meteors lesson: pin the reference frames you drew from, and rebuild after any move).
