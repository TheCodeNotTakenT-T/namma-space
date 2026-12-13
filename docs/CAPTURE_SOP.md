# Capture SOP

One or more videos recorded at walking pace. No extra hardware is required: a phone works, and a camera on a
gimbal works better. Several videos become one connected space (a hallway and the rooms off it, a whole
floor) when each one starts where the previous one ended. Our Round 1 classroom was filmed on a DSLR on a
gimbal at 1/500 s, f/8, 1080p 50 fps, in 4 min 47 s.

**On Android, film with [Namma Capture](../capture-app/):** it sets and locks everything below by itself and says on screen
what to fix while you walk. The rest of this page is the same advice for any other camera.

## Camera settings

- Main 1x lens (not ultra-wide), landscape, standard video, **1080p at 30 fps**. Keep each video at or below
  **4 GB**. The app targets about 188 MB/min at 1080p and 450 MB/min at 4K and starts a new file before the limit.
  Check orientation before recording. The footage check flags portrait video.
- **HDR video off** (iPhone: Settings, Camera, Record Video, HDR Video; Android: HDR10+ off). HDR footage is
  decoded as ordinary video and its colours come out flat; the studio warns when it sees it.
- Turn off "super steady" or "ultra steady" modes: they crop and warp each frame differently. Normal
  stabilisation is fine if it cannot be switched off.
- On a camera: fast shutter (1/250 s or faster) so frames are not motion-blurred, and enough aperture depth
  (f/5.6 to f/8) to keep near furniture and far walls in focus. On a phone with a Pro/manual mode: shutter
  1/120 s or faster, ISO as low as the light allows, fixed white balance.
- Lock focus and, if possible, exposure and white balance (on most phones: press and hold on the screen). No
  zoom or lens switching while recording; portrait or cinematic effects off.
- Bright, steady light: daytime with every light on. Avoid shooting into backlit windows; keep doors, curtains
  and people still, and switch **ceiling fans off** (moving blades leave ghostly smears). Mirrors and large glass
  panes confuse the reconstruction; film past them, not at them. Patches of direct sunlight move during the
  capture; draw the curtain on them or film that part first.
- Light decides blur. In dim evening light a phone stretches its exposure and every turn smears: in our
  multi-room test 13-18% of each evening clip was blurred, and 4.5-11% of the same rooms filmed the next morning.
- Once exposure is locked, do not tap the screen again while recording: on most phones a tap elsewhere
  releases the lock. In our daylight test clips one room's brightness jumped four times (the phone
  re-exposed for a window); the other rooms had no jumps.

## Route through a room

Allow **3–5 minutes** for a typical room. Do one continuous take. Start with a door, furniture and some floor together. Turn once around the room for the light check, then face your starting view and hold steady. Let the check finish.

**Bright window, dark detail** · Before the light check, **Shade the window. Light the dark side.** Leave curtains, lights and doors fixed throughout. While recording, **Keep the window at the edge.** Move across the dark detail with its neighbours still in frame. If detail vanishes, adjust the room lighting before a new take.

1. **Eye-level loop** · Walk slowly along the walls at eye level, aiming diagonally in. Keep a nearby edge against a farther surface. Turn a little with each step. Follow the phone’s quarter-turn cue, usually about 10 s. Pause at doorways for 2.5 s.
2. **Floor at a slant** · Tilt down a little and turn slowly. Include feet of furniture and thresholds.
3. **Wall–ceiling line** · Tilt up a little and turn slowly. Keep the top of the wall in frame.
4. Spend the same **40 s** on **one** of these. The phone starts this pass once the first three rings have enough directions.
   - **Closer pass** (default) · Pass doors and furniture slowly, about 1.5 m away.
   - **Side views** (trial in Settings) · Keep the detail centred. Take two slow steps across. Use a clear stretch of floor. When you see **Side motion seen**, show the same detail from the other side. **Side motion unclear** means the phone couldn't confirm the sideways change. Check the video for two distinct viewpoints. Don't extend the take chasing the cue.
5. **Back to the start** · Face the way you started, then stop.

The phone counts 12 directions per ring, with at least 0.4 s of usable footage per direction. Aim for 10 at eye level (within 15°), 6 below and 6 above (15–55°). A pass can show motion without covering the chosen object. A flat wall can hide movement even on a genuine walk.

## Hallways

Walk down the middle facing forward, then come back facing the other way. At every doorway stop for
2.5 seconds and pan slowly into the room. Keep about a metre from the walls.

## Several videos, one space

- **Every video starts where the previous one ended.** Begin the new video on the same spot, facing the same
  way, and film it for about 5 seconds before moving on. The camera solve matches the end of each video with
  the start of the next; a video that does not overlap its neighbour cannot be joined.
- Walk slowly through every doorway you pass, in both directions if you can: doorways are where rooms join.
- If you can, end the last video where the first one started; the loop corrects drift over long distances.
- **Prefer one continuous video** (up to about 25 minutes and 4 GB) walking from room to room without
  stopping. In our multi-room test, rooms filmed as separate videos joined badly (two rooms 21.2 dB held-out,
  four rooms 12.5 dB, against 26.1 dB for one room alone); a stop-and-restart loses the overlap the
  camera solve needs. Split into several videos only when one take would pass 4 GB, and then overlap them as
  above.
- Use the same phone and settings for every video of one space.
- One video per room, corridor or staircase, named in walking order the way Techfest asks:
  **`R01_GF_Hall.mp4`, `R02_GF_Kitchen.mp4`, `R03_Stairs.mp4`, `R04_FF_Bedroom.mp4`, ...** (`GF` ground floor,
  `FF` first, `SF` second), each with a row in `capture_log.csv`. Put them in one Google Drive folder; the studio
  joins them in file-name order.

## Lessons from a 33-minute multi-room walk (10 Dec)

A 33-minute walk through several rooms reached 23.9 dB held-out. What held it back, and what to do instead:

- **Hold the phone at eye level for the main pass, and keep it there.** The walking view is placed at the
  phone's usual height (the median over the walk), because the reconstruction looks best from where it was
  filmed. In that walk the phone sat at about 1.1 m and moved up and down by 0.66 m. Hold it steady near
  your eyes (about 1.5 m) and keep low passes short: they should be well under half the video.
- **Walk slowly through narrow passages, twice, once in each direction.** Angle the phone so a door frame, a
  corner or the floor is always in view, never a plain wall filling the frame. Camera posing lost frames in a
  narrow passage: its plain walls give it nothing to match.
- **Shiny floors** (polished stone, tiles) reconstruct as several stacked layers because of reflections. The
  website stage now handles this along the filmed path. To help further, film the floor at a slant rather than
  straight down, and avoid lights reflected in it.
- **The ceiling: film it, but at an angle.** Do not point straight up at a plain ceiling (nothing to match, and
  the lights blow out). Once per room, stand near the middle, tilt up slowly from eye level until the line where
  the walls meet the ceiling fills the upper half of the frame, and turn slowly through a full circle keeping that
  line in view. Then tilt back down to a familiar view. The flat middle of the ceiling gets filled in from these
  slanted views. Keep it to about a tenth of the time in each room.
- **Pause at every doorway** for 2.5 seconds and look slowly from one room into the other, then walk through.
- **Finish where you started**, facing the same way: the loop corrects drift over the whole walk.
- **Test one room first.** Before filming a whole building, film one room (3 to 5 minutes) with these rules and
  build it. Its held-out score shows what the capture changed, within the hour, before you spend 30 minutes
  filming and several hours building.

## Before leaving

- Run the capture check on a laptop (next section) and re-film any clip it marks **Re-film needed** while you are still there.
- Pause the video at a few corners: edges must not be smeared or doubled.
- Optionally measure one clearly visible distance (a door height, a bench length). The website stage estimates
  the scale from the depth model and from how high the phone was held; a measurement lets you check it.
- Copy the original files straight to Google Drive; messaging apps recompress video.

## Check the clips before building

```bash
python -m namma capture-check path/to/clips          # a folder or files, in walking order; --json report.json
```

Keep the matching `<clip>_capture_report.json` beside a single video for pass times, coverage and the phone's turn limit. The checker measures the video independently. Without the report it cannot verify headings or loop closure. It recognises `_SideViews` in filenames or accepts `--side-views` after a rename. Without pass times it searches the whole video, so motion may belong to the first loop. Check each trial take separately.

- **Usable** means no issues found by the available checks. **Usable with weak spots** means review the named stretches. **Re-film needed** means fix the problem before leaving. A score alone cannot predict reconstruction quality.
- **Washed-out highlights** means more than 3% pure white (luma ≥250) in over 10% of samples. Live warnings use the last 0.5 s. If at least 20% is also dark (≤45) for 0.5 s, look for **Bright window, dark detail**. The verdict uses recorded samples. Median brightness below 55 is dim, below 30 needs a retake unless a dim setting was chosen.
- **Side motion seen** requires 1.5 s and 20 pixels of horizontal separation within 6 s at 320 pixels wide. Only samples 0.02–0.20 s apart with at least 25 corners, 50% tracked, mean brightness ≥55, at most 3% white and image motion ≤20°/s count. Horizontal spread (80th minus 20th percentile) must reach 0.45 px, 1.35 times vertical spread and 40% of the absolute horizontal shift. Each sample counts up to 3 px. This uses the camera alone.
- Check dips lasting at least 0.5 s. Sharpness below 60% of the surrounding 10 s or turns above the phone's shutter limit (10–35°/s, fallback 20°/s) need a retake above 15% of the take. For low detail (under 25 corners or failed tracking) the limit is 30%, for overlap under 50% it is 25%. Under 60% usable, more than three brightness jumps, or under 10 s needs a retake. Under 20 s gets a warning. The phone has gyro and lock information. Video-only checks estimate motion from pixels, so results can differ.
- Check format and overlap too. The laptop flags HDR, portrait, low resolution and rates below 24 fps. For consecutive clips, fewer than 40 verified matches at a join needs a retake, 40–99 is a warning.

## What the pipeline checks

Frame selection keeps only sharp frames (relative to the surrounding second), at least two per second and more
whenever the image moves quickly (about 7% of its width). Each video gets its own camera model. Frames are matched
with SIFT (the most precise poses); if it leaves frames unplaced, learned features (ALIKED + LightGlue) run on the
GPU as well, as they hold on to plain walls better. Camera posing stops with a report
if fewer than 50% of all frames can be placed and warns below 90%; it also names any video of which fewer
than half the frames joined the others. Cameras placed far outside the space are detected; the global solve is
refined by re-triangulation and bundle adjustment, and the slower incremental mapper is added for shorter walks
when the solve is still inaccurate. Training reports held-out image quality and stops below 16 dB PSNR.
The website stage finds the floor and places the walking entrance near the start in a supported view; if it cannot,
the site still opens for free flight and says so.
