# Capture SOP

One or more videos recorded at walking pace. No extra hardware is required: a phone works, and a camera on a
gimbal works better. Several videos become one connected space (a hallway and the rooms off it, a whole
floor) when each one starts where the previous one ended. Our Round 1 classroom was filmed on a DSLR on a
gimbal at 1/500 s, f/8, 1080p 50 fps, in 4 min 47 s.

**On Android, film with [Namma Capture](../capture-app/):** it sets and locks everything below by itself and says on screen
what to fix while you walk. The rest of this page is the same advice for any other camera.

## Camera settings

- Main 1x lens (not ultra-wide), landscape, standard video, **1080p at 30 fps**. Each video must be under
  **4 GB** (the cloud GPU rejects bigger files before copying them): 1080p is about 100-130 MB a minute on most
  phones, so 4 GB is roughly 30 minutes; 4K fills 4 GB in about 10 minutes. A 5.15 GB
  Auditorium video had to be re-exported. A video filmed with the phone upright is
  turned the right way automatically.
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

1. Start where a doorway, furniture and some floor are visible together.
2. Walk a slow loop around the room close to the walls, aiming diagonally into the room rather than straight
   at a nearby blank wall. Move your body; do not only rotate in place.
3. Keep part of the previous view in frame at all times. At corners take a small step and turn a little,
   several times, instead of one fast 90° pan (about 5 seconds for a quarter turn).
4. Return to the start (this closes the loop), then cross through the walkable middle and show furniture from
   several sides.
5. Do one lower pass looking slightly down at the floor, furniture legs and door thresholds: the collision
   surface for walking is built from these. Hold the phone lower for it (chest or waist height): views from
   more than one height give furniture its shape; a single height leaves it flat.
6. Tilt up gradually for upper walls and ceiling, then return to a familiar view.

## Hallways

Walk down the middle facing forward, then come back facing the other way. At every doorway stop for a few
seconds and pan slowly into the room. Keep about a metre from the walls.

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
- **Pause at every doorway** for 2 to 3 seconds and look slowly from one room into the other, then walk through.
- **Finish where you started**, facing the same way: the loop corrects drift over the whole walk.
- **Test one room first.** Before filming a whole building, film one room (3 to 5 minutes) with these rules and
  build it. Its held-out score shows what the capture changed, within the hour, before you spend 30 minutes
  filming and several hours building.

## Before leaving

- Run the capture check on a laptop (next section) and re-film any clip it marks RE-FILM while you are still there.
- Pause the video at a few corners: edges must not be smeared or doubled.
- Optionally measure one clearly visible distance (a door height, a bench length). The website stage estimates
  the scale from the depth model and from how high the phone was held; a measurement lets you check it.
- Copy the original files straight to Google Drive; messaging apps recompress video.

## Check the clips before building

```bash
python -m namma capture-check path/to/clips          # a folder or files, in walking order; --json report.json
```

On a laptop CPU it takes about a third of the footage's length for 1080p. For every clip it reports, with times:
stretches that are **blurry** (sharpness below 60% of the surrounding ten seconds), **turning too fast** (above
about 30 degrees per second, where phone video smears), **too little detail in view** (a plain wall or floor filling
the frame), **brightness jumps** while the view barely moves (exposure not locked), HDR video, portrait
orientation, low resolution, and dark or blown-out footage. Each clip after the first must **join** the one before:
SIFT features from its first seconds are matched with the previous clip's last seconds, and fewer than 40 verified
matches means the camera solve will probably not connect them. A clip marked RE-FILM is worth filming again before
spending hours on a build; CHECK means the flagged stretches will come out thinner or softer. The thresholds are rules
of thumb from our own captures, not guarantees.

## What the pipeline checks

Frame selection keeps only sharp frames (relative to the surrounding second), at least two per second and more
whenever the image moves quickly (about 7% of its width). Each video gets its own camera model. Frames are matched
with SIFT (the most precise poses); if it leaves frames unplaced, learned features (ALIKED + LightGlue) run on the
GPU as well, as they hold on to plain walls better. Camera posing stops with a report
if fewer than 50% of all frames can be placed and warns below 90%; it also names any video of which fewer
than half the frames joined the others. Cameras placed far outside the space are detected; the global solve is
refined by re-triangulation and bundle adjustment, and the slower incremental mapper is added for shorter walks
when the solve is still inaccurate. Training reports held-out image quality and stops below 16 dB PSNR.
The website stage finds the floor and places the walking entrance where the first video started; if it cannot,
the site still opens for free flight and says so.
