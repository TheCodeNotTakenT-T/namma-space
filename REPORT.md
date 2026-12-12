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
