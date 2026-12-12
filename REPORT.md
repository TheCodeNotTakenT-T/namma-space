# Namma Space • field notes and results

Starting point `1053f9a` on `astra`. All work stays local.

## First visit, before reading the project notes

* Classroom. The fans, desk edges and light on the benches made a convincing first impression. I had to wait for the 17.1 MB download and then the floor before I could even search. I chose Door 2. The first cue told me to bear left in six metres while the route went right. The walk passed through a cloudy patch and ended looking into a blur beside a window. The label said five sightings. I wanted to see one of them. At 390 × 844 the title ran into Tag places and the turn card read “Arrive at…” with the distance cut off.
* Common room. The table tennis table was the first thing I recognised. After walking and turning to face a door, I tried to find my way back. Both doors had distances. The table had 123 sightings and “No route”.
* Studio. In a 1280 × 720 window the louder, earlier button was the one I was advised to skip. The sample was finished but the first thing I saw was setup. The download started 2,352 pixels down the page. I would have worried that I needed to reinstall something to get my result.
* Capture. No phone or emulator image here, so I walked through the Compose screen content. The return guide gives me a place I can recognise. An alarm asks me to film “this part” again but I lose that moment when I stop. On a bad take the first action is destructive.

## What to test

The clearest failures were finding a real object, arriving facing it and knowing whether to trust a label. I will compare approaches that use the original observations, the walkable floor and the visitor's actual heading. Other checks cover the first action and result in Studio, recognising a failed stretch of video in Capture, and a controlled local training comparison.

## Camera AR first

The previous phone path had zero camera labels, zero floor arrows and one flat pointer gated by a route, Start and a compass reading. On a phone with only relative orientation that gate could stay closed. I cannot determine which condition failed on the realme.

First checkpoint. Added a camera projection for both landscape and portrait, including the cropped edges of the live video. Nine camera and guidance tests passed. These check geometry only. The full camera experience and footage measurements are still in progress.

## Earlier checkpoints on astra

* Studio sample, 1280 × 720. Download moved from y = 2,352 to 305. On a clean start Connect moved from 545 to 244 and Find videos from 861 to 487. I selected two local dummy files in walk order. Build appeared only after selection. I did not start an install or connect cloud services. Check the first screen on the next ordinary session. Undo with `git revert 442357b`.
* The same sample's old training record read 6,418 splats, 13.5 dB and 0.952 SSIM. Before, Studio showed 0.00 M, 0.0 dB and 0.000. Now the expanded panel shows the recorded metrics and stayed open across refresh. Check a finished job after reopening. Undo with `git revert d846267`.
* Debug Capture has a separate install and recording location in `1a5a7c7`. Actual side-by-side installation still needs the phone. Undo with `git revert 1a5a7c7`.

## Set aside

The interrupted experiments on approaches to furniture, Capture recovery and the training loss are saved in `codex/before-ar` at `24e0221`. They need more verification before use.

## Finding the camera in a new build

The website stage now turns up to 128 views into a camera map. Each landmark carries a 3D position from the reconstruction and 192 light/dark comparisons. The map for the public Room test was 2,766,175 bytes. Visual matching estimates the camera's position, direction and focal length and rejects matches that cluster in one patch. The old sensor path had no way to estimate the starting pose from the picture.

First replay, using `tests/ar_views.py` then `viewer/scripts/ar-replay.mjs`. Of 311 public Room images, every eighth image was kept out of the reference map. The matcher returned a pose on 38 of 39 queries. For test points across those views, median angular error was 0.076° in both the centre and lower part of the image. This is a same-camera test, with geometry shared through the original camera solve. It is not phone accuracy. The previous phone viewer projected no landmarks so its angular error is undefined. Real-phone checks and the effective coverage after confidence checks follow below.

## Through the camera

Sensor AR now opens directly into the camera. A route and an absolute compass are no longer prerequisites. With a new camera map, the phone matches frames in a worker, then uses relative motion between fixes. Two agreeing estimates are required before showing a new position. If matching stops, labels disappear after 1.4 seconds with motion data or half a second without it. Search, taps, perspective floor arrows and the turn indicator use the same place IDs and walkable surface as the 3D viewer. The estimated state is labelled. Older builds need a viewer update and manual alignment or a regenerated website.

Production viewer built successfully. Twelve tests passed for camera, tracking and directions, including a false jump, expiry, relative turns and manual reset. These tests don't exercise the realme's camera or sensors. The new camera path is for phones without ARCore. WebXR keeps its previous route mode.

## How accurate was the camera overlay?

I calibrated 90 frames at 3 fps from our 30-second classroom clip. All 90 registered, with 0.79 px mean reprojection error. I withheld views from the camera map and compared the browser code's projections with projections from those solved poses. Labels use test rays at two depths, arrows use the actual six corners of each floor chevron at four distances on a level test plane. Errors below are angles at the lens, in degrees. They exclude hidden frames. The same reconstruction provided geometry and reference poses, so this tests image alignment, not the survey accuracy of a tag, floor or building.

| Query | Shown | Label median / 90th / worst | Arrow median / 90th / worst |
| --- | --- | --- | --- |
| Classroom, every eighth view repeated to test a stationary hold | 9/12 | 0.067 / 0.236 / 0.703 | 0.041 / 0.185 / 0.511 |
| Same with 10% cut from each side and brighter pixels | 8/12 | 0.123 / 0.531 / 1.483 | 0.062 / 0.517 / 1.641 |
| Nine four-frame walking sequences, no motion sensors | 21/36 | 0.106 / 0.347 / 1.833 | 0.058 / 0.273 / 1.856 |
| Public Room test, same stationary procedure | 37/39 | 0.075 / 0.267 / 0.784 | 0.052 / 0.208 / 0.622 |
| Wrong room, public queries against classroom | 0/39 | no false fixes observed | none drawn |

Initially the stationary matcher accepted all 12 classroom views, including one with 8.39° label error. I raised the minimum to 20 matching landmarks. In motion, the first tracker showed 23 frames but one lens estimate jumped 18% and the worst label missed by 6.08°. Rejecting lens changes above 7% and hiding on a missed fix without motion data cut this to 1.83°. In nine short sequences nine first frames must wait for agreement, leaving 21 of 27 subsequent frames shown. All 504 expected arrow vertices on those frames projected. This replay doesn't simulate real sensor timing, hand shake, changing lenses, a different day's light or walking between video frames.

To repeat, run `PYTHONPATH=. ~/namma-test/lab/bin/python tests/ar_classroom.py output/solve` in WSL with a fresh output path. Use the same Python prefix for `tests/ar_views.py output/solve output/held` and `tests/ar_views.py output/solve output/moving --walk`. Run `node viewer/scripts/ar-replay.mjs output/held`, then with `--stress`, then with `output/moving`. A new global solve may vary. For the public test replace the dataset with the benchmark Room dataset and pass its replay folder to the classroom command as `--other=output/ar-room`.

**Under two minutes on the realme.** Use a site rebuilt with this code from the matching solved job, over HTTPS or localhost. In the room tap AR, allow the rear camera and face a distinctive tagged object. Wait for Visual match. Check the label points to the right object, then tap a distant label or search for one across the aisle. Tilt down, turn and take a few steps. Yellow arrows should turn along the free floor. Cover the lens for two seconds. The labels should go away, then return after you uncover it and hold steady. A wrong pin, a path through furniture, persistent stale markers or no recovery is a failed test. Older sites have no camera map. Nothing has been published.

The full 90-view classroom map took 726,045 bytes or 329,824 bytes zipped. `tests/ar_package.py output/ar-class` verified the manifest, SHA-256 digest, file contents, archive and that a missing solve left the previous files intact. The camera map contains 3D points and binary descriptors. The camera feed stays on the device. Only users who open camera mode download the map. No new dependencies or services.

## Where the arrows go

On the three local scenes, 14 of 15 tagged places had a route from the entrance. Now all 15 do. In the common room, the nearest walkable polygon to the table tennis tag was on top of the table, disconnected from the floor. The new 2.17 m route ends beside the table, with an unobstructed view. The tag stays on the table. Only object categories can use this fallback. The camera checks from the visitor's location. Guided 3D walks can stop a little earlier and turn toward the tag. A blocked approach gets a warning. I would check both automatic door tags in the new classroom by eye, particularly Door 2.

`node viewer/scripts/ar-routes.mjs data/scene-library/common-room-366 data/scene-library/classroom-new-pipeline data/scene-library/classroom` rebuilt navigation from the collision meshes. At a test lens height of 1.08 m the first camera floor lookup found 79 of 114 samples. Trying plausible phone heights found all 114. Straight-line interpolation between route corners missed the mesh vertically by up to 15.5 cm. Each chevron now takes its centre height from that mesh. These are mesh coordinates, not measurements against the real floor. Test by searching for the table and approaching from the other side.

With our classroom frame fed through a browser video stream I saw two test pins at 390 × 844, tapped one and saw a 4.4 m sign and yellow chevrons, also at 844 × 390. Search worked and Exit AR ended the video track. This used a fixed simulated orientation, a test path and no obstructions. It verifies the UI only. In a background preview throttled to one frame per second, the overlay without motion data can disappear before repaint. I kept the short timeout. All 89 viewer tests passed. The production build includes a 6.2 KB camera worker. The existing main bundle is still large.

**Upright phone overlap.** The DSLR clip is wide. I resampled it to a 252 × 448 upright view with a wider lens (360 px focal length), repeating the edge pixels outside the actual image. This simulates restricted overlap. It cannot supply genuine camera detail above and below. The regular matcher showed 5 of 12 stationary classroom views. A second pass through the central band, only when portrait matching fails, brought this to 8 of 12. Median and 90th percentile label errors were 0.136° and 0.392°, chevrons 0.065° and 0.252°. The portrait walk was harder, with only 11 of 36 frames displayed. Wrong-room matches remained 0 of 39. Use `--portrait` with the replay commands. When the phone struggles to match, pause and try landscape. Realme performance and recovery under motion remain open.

## Getting into AR on a phone

At 390 × 844, the venue name overlapped the toolbar. The Door 2 card covered most of AR. With camera mode available the route sign showed **zero** words of its instruction and no distance. Now the launcher has its own space beside search. The whole instruction and distance fit at both 390 × 844 and 320 × 650. The venue name remains on the map. The new classroom entrance faced 88° away from the first leg. Instead of announcing “Bear left in 6 m” immediately, the sign said “Turn right now”, followed by the 12 m total and time estimate. The future bend remains in the steps. The common-room search for “ping pong” led to an enabled Directions button and 2.2 m to a viewing spot. These checks used a browser, with sensor mode forced. Check that the phone's keyboard leaves the search results usable.
