# AR on codex/ar-anchor

**Ready for a phone test.** Local branch from `merged` at `8567822`. No upload or live change. Use this viewer on a separate HTTPS test copy with the original room’s `scene.json`, corresponding `ar.json`, collision, splats and places. The existing link still runs its old viewer. No retraining is needed if those files belong to one solve. Saving requires the published room’s editor service. An ordinary static copy is read-only.

### One 90-second phone walk

1. Open the test room’s editor link on the ARCore phone. Leave the 3D view somewhere else. Stand about 2–3 m from a tagged door, at least one step sideways from that virtual view. Tap AR, allow the camera and face detailed furniture. Look for **True AR · Visual match** without tapping Place. If it offers Camera AR, note the status and try that. Record this separately as a fallback.
2. Tap the door label. Check the pillar against the real threshold, turn a quarter turn and face back. Walk one measured metre towards the door. The sign should turn with you and the distance should drop by roughly a metre. The pillar should stay at the door. Walk sideways, then back. Labels should stay on their objects or disappear when tracking becomes uncertain.
3. With a visual match, tap **Tag**, tap a solid, distinctive object and check the preview dot and distance. Save a useful name. After up to a minute open the visitor link in a fresh tab. Find the name in 3D and AR. The visitor should have no Tag button.

**Fail the automatic test** if the phone needs Place, a pin names the wrong object, the pillar is more than about 30 cm off the door, or the one-metre walk changes a straight clear route by less than 0.7 m or more than 1.3 m. Note time to first match, the exact status if it stalls and whether the system notice covers any button. These are proposed phone acceptance limits. The phone has not been tested here.

### Where the markers landed

Median miss in centimetres, before → after. “Tracked” counts frames where the corresponding mode would allow a position. The remaining frames are omitted from error calculations. Test targets are fixed in each sequence. Visibility, crowding and wall rejection can further reduce what is drawn.

| Known poses | Mode | Tracked | Floor beacon or endpoint | Object pins |
|---|---|---:|---:|---:|
| Moving classroom, 36 | True AR | 36 → 24 | 122.55 → 0.71 | absent → 0.71 |
| Moving classroom, 36 | Camera AR | 21 → 21 | 0.34 → 0.34 | 0.43 → 0.43 |
| Upright classroom simulation, 36 | True AR | 36 → 21 | 122.55 → 1.30 | absent → 1.31 |
| Upright classroom simulation, 36 | Camera AR | 11 → 15 | 0.93 → 0.93 | 0.79 → 0.79 |
| Public Room, 39 stationary pairs | True AR | 39 → 37 | 122.55 → 0.67 | absent → 0.68 |
| Public Room, 39 stationary pairs | Camera AR | 37 → 37 | 0.68 → 0.68 | 0.98 → 0.98 |

**These are replay values, not measured phone accuracy.** The old manual alignment assumed a deliberately wrong 3D starting view, one metre forward and 20° off. Ideal starting alignment would have zero error in this simulation. The new XR test uses ideal relative tracking and solved camera optics. Ground truth is the held-out reconstruction pose with one unit treated as one metre. XR measures 3D displacement. Camera AR measures lateral projection error at the real target depth. Its old arrows had no beacon, so the old endpoint is a proxy. Public Room repeats each held-out image twice to test a still phone. Pin locations are test targets, unrelated to detector naming quality.

On public Room the new XR beacon and pin worst misses were 2.35 and 2.51 cm. Both Camera AR versions reached 3.29 and 7.03 cm respectively. On the classroom landscape replay the worst misses were 2.31 and 2.39 cm for XR, 3.98 and 2.89 cm for Camera AR. The accuracy of the original tags, the building’s scale and any error in the physical floor are additional sources of real-world error.

**Checks.** All 131 viewer tests passed serially, including both localhost building tests. The production build passed with a bundle size warning. In headless Chrome, the built classroom also returned to 3D after both sensor camera and XR access were refused. The external font stylesheet was blocked in that offline test. Local replay inputs and screenshots stay in ignored `output/`. See below for commands, limitations and individual checks.

**Undo.** The original merge and all earlier branches are intact. For the whole change use the original merge. To undo individual changes use `git revert` with these commits, newest first when removing dependencies. Map packaging `ff624fd`, camera release `b4e75bc`, upright matching `8e5894c`, doors `ff92f54`, tagging `3db611c`, floor `f02962f`, directions `4fb9a42`, overlay `a29809f`, registration `2c94b45`, baseline replay `caf8adb`.

### Implementation evidence

**Keeping maps in a building.** The local room server and the building exporter previously dropped the AR map. The two-room export test first failed with a missing map. Both rooms now retain their exact checked bytes. Changing the checksum, mesh or scan independently kept the map out. The existing classroom (427,293 bytes) and public Room (2,766,175 bytes) landmark files passed validation. No additional metadata or source images travel with the map.

Geometry-only imports lack the solved images. For each such room, put `scene.json` and `ar.json` from the **same build’s** `site.zip/scene/` together under `data/scene-library/<id>/camera-map/` before exporting the building. Leave the room’s main manifest in place. A missing or mismatched pair still permits 3D walking. Test on the phone with two real linked rooms to confirm the doorway and relock. Revert the map packaging commit to undo.

**Camera fallback.** I made the simulated XR session take 250 ms to release the rear camera. Switching straight to Camera AR failed with “Camera unavailable”. Waiting for release fixed that same test. Two other simulated phones, one refusing immersive mode and one with no WebXR, opened the ordinary camera and matched the classroom. Search showed Door 1 at 2.6 m and Exit stopped the stream. The production desktop viewer opened the local classroom, found a door and showed the usual phone prompt with zero camera requests. Hardware permissions and switching latency still need a phone. Revert the camera release commit to undo.

For the optional Chrome replay, run `python viewer/scripts/ar-browser.py` at repository root with Python Playwright, Chrome and the local classroom replay in `output/ar-walk`. The test drives the actual UI and worker with a simulated XR session and ordinary video stream. The fixture supplies the navigation bridge and fake save. The separate venue test uses the real handler in memory. No service is contacted.

**Upright phone fallback and drift test.** When the ordinary upright solve and its centre crop both lack support, the matcher can now check nearby reference views together. It still needs 28 different image corners on the crop, the existing rotation and fit checks and two agreeing fixes. This is a fallback only. Undo by reverting the upright matching commit.

I resampled the held-out landscape images to 252 × 448, focal length 360 px. Pixels outside the original field repeat the edge and add no real detail. On the moving classroom, simulated XR coverage improved from **15 to 21 of 36**, with median beacon miss 1.23 → 1.30 cm and worst pin 3.01 → 5.00 cm. Camera AR improved from **11 to 15 of 36** with median endpoint miss 0.93 cm both times, worst endpoint 3.82 → 5.08 cm and worst pin 4.19 cm both times. The extra frames cost some precision. At 420 px both methods tied their previous coverage (14 XR and 11 camera). Neither focal length changed the public Room result (37/39). At 420 px its worst camera pin missed by 15.53 cm in both versions. Neither mode accepted any of 75 upright wrong-room images tested in both directions at 360 px. These tests use transformed pictures, so real upright coverage remains unknown.

Repeat with `node viewer/scripts/ar-placement.mjs output/ar-walk --portrait`, adding `--single` to disable combining and `--focal=420` for the other lens. For `output/ar-room --drift`, I repeated each confirmed view and injected 24 cm of tracking shift and 3° of yaw over 12 updates. Across 37 stationary trials the median final beacon miss fell from **35.26 cm with the first anchor frozen to 4.92 cm with corrections** (worst 36.62 → 6.48 cm). This isolates correction lag. It cannot predict ARCore drift.

**6 · Linked doors.** Previously AR ended with a route to the first door. Search now includes the other rooms in Building Mode. The sign gives the distance to the next door. True AR switches rooms when a confirmed pose moves from at least 28 cm inside to over 12 cm beyond that door. Either mode can tap Enter nearby. A missing map or failed load gets an explicit stop message. The old labels disappear and the next room must match independently. The 3D walk still uses its original crossing rules.

Three tests cover crossing, walking past, a different floor, lost tracking and local ids through intermediate rooms. In Chrome, a scripted link first showed the no-map warning, then routed to Gate (0.5 m), switched with no tap and showed zero pins before a new match. Only Reception appeared afterwards and guidance resumed. The two test rooms reused one classroom image and a simulated room loader. Real two-room geometry, download time and memory on the phone remain unverified. A doorway that fails to load can be retried by walking away and returning. Revert the linked doors commit to undo.

**5 · Editor-only tagging.** With the published room’s editor link, wait for Visual match, tap Tag and tap a real object. Check the preview dot and distance before naming and saving. The new ray starts at the real camera and uses the first collision surface. Missing geometry can land on the background, so cancel if the dot is wrong. No hit or uncertain placement gives no point. A visitor gets no Tag button. The existing same-origin venue service checks the key. A changed venue, failed save or rejected key cannot update the display. This uses the single-room live service. Static copies and building paths without that service cannot save.

Before, a visitor had to leave AR to tag. In the local simulated XR browser, I tapped, named and saved a point and saw its selectable label without leaving. The visitor fallback had no Tag control. Two ray tests (portrait crop and asymmetric landscape) returned the near surface with under 0.001 mm numerical error. The real venue handler with an in-memory store accepted one editor write. Missing, incorrect and stale attempts made zero additional writes. A new reader found the new name in the shared search index with its original coordinates. No real site was written. Live propagation, the phone keyboard and the real collision fit need checking. Revert the editor commit to undo.

**4 · Floor and controls.** Before, the only ray had to hit something and the first hit could even be a wall. The confirmed replay now needs zero hits. Manual fallback requests a second ray angled down, checks slope, distance and plausible height and waits for 100 ms of stable floor. In a synthetic hit stream, a wall and high tabletop were rejected and the second ray produced a ring after 110 ms. This measures filtering, not ARCore’s plane discovery time. Hints progress from turning towards details to moving sideways near a floor edge. When camera access is missing or a match takes too long, Camera AR is one tap away.

[360 × 720 manual fallback](output/xr-manual.png) in Chrome with only the down ray returning a plane. Place and Exit AR were both at least 44 px high and ended above y=120. Place, Reset and Exit were exercised without a map. Manual labels stayed hidden. Confirm the Android full-screen notice clears these controls and time the first match on the phone. Revert the floor commit to undo.

**3 · Live directions.** The old straight-route helper returned an arrival step at 2.6 m. The new sign follows the phone heading on each frame and refreshes the route from the current mapped floor every 200 ms. It distinguishes a walkable stopping point from the tag itself. A blocked or faraway object cannot count as reached. Camera AR also gets a projected destination ring on a confirmed fix.

Chrome showed “Follow the arrows” at 2.6 m, then 1.6 m after one simulated metre without another image. Three tests cover left, right, turning around, backtracking, bends, obstacles and the last metre. On hardware, check an actual step and a turn in place. Revert the live directions commit to undo.

**2 · Pins and search inside True AR.** A phone can open AR without choosing a destination. Both modes now use the same search, depth and wall checks, selection and pin layout. All local tags are eligible. Overlapping, behind-camera, blocked and uncertain pins stay hidden. The old floating name above the beacon is gone. The overlay says Visual match, Tracking only or Manual estimate. If the browser refuses immersive controls the ordinary camera starts instead.

In headless Chrome I supplied a held-out classroom image as an XR camera texture and no plane hits. The real renderer, asynchronous readback, hash-checked map, worker and controls went from zero interactive labels in the old XR to [two selectable test pins](output/xr-fixture.png). A tap selected Display and searching selected Door 1. Both showed 2.6 m. Simulated tracking loss hid both. Exit removed the view. This screenshot shows the DOM overlay alone. Confirm against the physical objects on a phone. Revert the overlay commit to go back to the previous XR workflow.

**1 · Visual registration.** Two consistent solves now tie the XR tracking space to the reconstruction. Each solve uses the camera pose at exposure and the focal length and optical centre from the XR projection. Live tracking supplies motion while the worker runs. Later fixes correct drift. A conflicting match hides the overlay until corroborated. Manual estimates never count as confirmed. The reader samples a small image locally through [WebXR camera access](https://immersive-web.github.io/raw-camera-access/), which requires browser support and permission.

With the same held-out walk, simulated XR accepted 24/36 exposures. Beacon errors were **0.71 / 0.89 / 2.31 cm**, test pins **0.71 / 1.18 / 2.39 cm**. Both modes accepted 0/39 wrong-room queries. Reproduce without `--before`, then add `--other=output/ar-room`. Three unit tests cover latency, outliers, reacquisition, drift, stale locks, manual uncertainty, sensor axes and off-centre optics. This first commit isolates the solver and texture reader for review. The viewer integration follows separately. Revert the integration before reverting this solver.

From the read-only local fetch of merged at `8567822`. The tested build and phone recording are not in this checkout. No visitor data, keys, deployments or private footage were used. The starting evidence is the reported phone walk and the local classroom replay.

**Before.** The floor ring provided a height but never located the phone in the room. The sign called the last leg “Arrive” before arrival. The camera mode had a visual map, while True AR only drew the chosen destination. The baseline replay (`node viewer/scripts/ar-placement.mjs output/ar-walk --before`) modelled a 3D start one metre ahead, turned 20°. The beacon missed by 122.55 cm on every frame. No True AR object pins existed. Camera AR showed 21/36 frames. Its projected endpoint missed by 0.34 / 2.23 / 3.98 cm and pins by 0.43 / 1.28 / 2.89 cm (median / 90th / worst).

These are tests of registration against held-out camera poses. Each of nine four-frame sequences has one fixed 2.6 m floor target and three object targets. One reconstruction unit is treated as one metre for the experiment. XR errors are 3D distances in a simulated metric tracking frame. Camera errors are lateral misses on the plane at the true target depth, including the route endpoint as a beacon proxy. The camera used to draw arrows only. The tests exclude the survey error of the reconstruction, real phone tracking, tag accuracy and unshown frames. No synthetic scene is shipped.

# Studio smoke test on codex/studio-smoke-retry

13 December 2026 · Branched from `codex/camera-start` at `818b593`. Studio only. The smoke test, driver, pipeline and default build are unchanged.

**After a failed check** the studio explains what stopped in the first 20 seconds of the first video. For an empty mesh it says the check couldn’t find any 3D surfaces. A dark opening is a possible explanation. The studio cannot infer the lighting from that error alone. The original message is under Technical details.

Previously the only recovery button was **Carry on**. It still retries normally. **Build anyway** now starts the remembered full build with the existing `--resume --skip-smoke` option for this click only. The full build can still fail. A previous failed sample alone cannot add this button to a later full-build error.

**Local proof.** [Before](output/studio-smoke-test/before.png) and [after](output/studio-smoke-test/recovery.png) show the same simulated one-video failure in Chrome at 1100 × 800. Seven studio tests passed and `marimo check notebooks/namma_space.py` passed. I also clicked the actual notebook controls in an isolated local app. The real driver made the stage decisions. Local substitutes supplied the job record and recorded stage calls in place of the GPU and cloud operations.

| Click | Sample runs | Full runs |
| --- | ---: | ---: |
| Build the space with a failing sample | 1 | 0 |
| Carry on after that failure | 1 | 0 |
| Build anyway after that failure | 0 | 1 |

The new button disappeared after the full run. Tests also blocked a stale click and a second start while a job was running. No footage was opened or published. The reported 35.8 dB result is the field observation that motivated this change. It was not rerun. The remaining live check is to confirm that a real failed sample resumes the intended footage and reaches the full job on molab. Revert this one studio commit to undo.

---

# Camera start on codex/camera-start

13 December 2026 · [Install Namma Light](output/Namma-Light-0.8.0.apk) · Android 10 or newer. The local APK is in ignored output. It installs separately from both Namma Capture and Namma Field. It writes to `Download/NammaLight`. Use the existing app again to switch back. Reverting this packaging commit restores the Field preview ID, label and folder.

**Verified here.** The offline debug build and all 75 camera tests passed with zero skips. Android build tools verified the APK signature, label, package `com.rpk.nammacapture.light`, version `0.8.0-light` and absence of internet permission. SHA-256 `7004B9D7538A11F37A299585FDC958EC93C7E4BF67244AB2C69535CCC610D718`. No emulator or physical phone was available.

## What still needs a real phone

Allow about five minutes on the phone without a barometer. Use an ordinary room with a bright window, overhead light, dark furniture and a distinctive doorway. Keep the lights, start and route the same for any comparison with the previous app.

1. Open in Normal. Pick Manual, tap Set start and wait ten seconds. Check the skip explanation and tap Use Normal. Turn slowly, pause at 9/12 and check that the missing direction is correct. Finish 12/12 and pause again. Only Record should start the take. Check legibility on the narrower screen and confirm there is no persistent focus banner.
2. Tap Record, immediately switch away during metering, then come back. Retry if prompted. Confirm that the old request never starts a take and the new tap starts exactly one. A true camera disconnect may require a separate device test. Also check the fallback if the device lacks manual exposure control or usable sensor data.
3. Film from the doorway, include the light and dark sides, cover the rings and return to the opening without tapping Stop. Check that the overlay aligns, Hide start dismisses it and the app never praises a poor frame. Repeat on the second phone with step detection off if possible.
4. Check Camera on the verdict. More than 2.5% peak white on the same route, or no improvement in the dark side when there is room to raise ISO, counts against this change. Compare the same dark object in both videos and check brightness in the timeline. A simulated win cannot decide the phone result.
5. Save a short Manual take. Confirm both JSON reports agree with the two CSV rows, including the actual shutter and ISO where available. The Manual row should show zero headings and `manual`. Next clip should return to Normal.

## Camera changes and proof

**Retrying a dropped camera.** A missing session at Record used to leave the start screen waiting. It now says “Camera unavailable. Try again.” A disconnect also cancels the pending start. A new tap owns a new timer and lock callback. Results from a previous session or request cannot supply the next lock reading, and recorder errors are checked against the current recorder.

Two tests simulate the missing session, a successful retry, a double tap and a delayed completion arriving after cancellation. Even with the same clip name and time, the old callback could neither start nor clear the new take. Device callbacks and the actual retry button still need a phone. Revert this retry commit to remove the checks.

**Reading the result on the phone.** The verdict’s Camera section and JSON numbers now show the most white in any analysed frame (`peak_white_pct`) and the percentage of analysed frames below 55/255 (`dim_frames_pct`). Previously the report only summarised how often clipping exceeded 3% and the overall median brightness. The new readings do not change the verdict. A five-second test with one dim second and a 2.51% peak reported 20% and 2.51%. Without frames neither value is shown. The 2.5% and 9% tests still give usable and weak spots respectively. Compare the display against `white_share` and `brightness` in the timeline. Revert the verdict readings commit to remove these two figures.

**Further checks on 3, 5 and 6.** All four synthetic rooms now run through the same 25°/s gyroless sweep and confirmation as the app, with the difficult views last. A fourth window, already clipped across one sixth of the preview, held the simulated result to 2.22% white at ISO 1231. Dark detail was only 41/255 in that case. There is no promise of a simultaneous lift in every room.

A test caught “Looking good” on the first backlit frame, before a sustained warning took effect. The same frame now prompts “Bright window, dark detail” and “Keep the window at the edge.” Each automatic bypass now explicitly says “No check” with the cause and action. All 72 tests passed including the single-line width checks. Revert this follow-up commit to undo the extra coverage and immediate glare cue.

**8 · A record of the light check.** The old CSV had eight general fields. JSON only counted directions when there was a room exposure. Both now use the same eight extra fields, under `light_check` in the report. They include mode, measured and total headings, the measured sector mask, shutter time in nanoseconds, ISO, app or camera control and the reason for skipping. A blank skip reason means a full check. Unknown exposure readings are null in JSON and blank in CSV. The camera readback takes precedence when present. For app control with no readback the chosen settings are recorded. The timeline remains the place to check changes while filming.

Three unit tests cover all six skip reasons, a full 12/12 result, two measured directions, missing metadata, names with commas and quotes, and keeping earlier eight-column rows. The verdict flags a failed report or log save. Check both files in Downloads on the phone after a Normal take and a Manual take. Revert the light logging commit to restore the old format before collecting new clips.

**7 · Automatic start view.** Previously the user had to try to stop, then choose Guide me back. The app now stores an actual opening frame within the first two seconds and keeps checking even after an earlier loop closure. Once the three rings are covered, two recent visual matches (at least 18 each after leaving the view) or a fresh return on a working path estimate show the faint guide. The stronger 25-match closure test remains separate. Hide start dismisses it for the take. It also disappears when the evidence expires. The overlay doesn't consume the final pass or stop the camera.

Two automatic tests cover a return with zero steps, a path-only return without false closure, missing coverage, stale or single matches, continued pass timing and dismissal. On the phone, begin at a distinctive view, leave it, finish the rings, turn towards it and check automatic alignment and dismissal. A blank start can still need Guide me back. Revert this commit for manual-only guidance.

**5 and 6 · One readable action.** The badge used to outlive the light warning and “Looking good” could appear beside a poor score. Darkness now keeps an actionable warning. A stronger fault takes priority and the same lock alarm no longer takes two message areas. Praise requires live quality of at least 80. A synthetic 52% recovery now says “Steady the phone” and returns to normal once quality recovers. A 14-second dark sequence still warns. The classroom replay found all six returns, with zero false matches and no extra recovery prompts in 300 untouched frames.

Before recording, the centre gets back the empty left rail. The old clipped turn instruction is a short direction and a count. The coach wraps without an ellipsis, scrolls on overflow and never crossfades two instructions. A host JDK text measurement at 1.1 text scale tested issue messages, start paths and the two passes. At 480×270 usable dp the largest tested cue took 106 of 198 dp, at 640×320 it took 86 of 248 and at 880×392 it took 67 of 320. Each skip reason fitted on one line. This is a layout estimate. Check actual Android fonts and screen cutouts on the two phones. Revert the coaching commit and the preceding start screen change to undo.

**1, 2, 4 and the start screen · A deliberate start.** Previously a saved fixed exposure looked like bare shutter numbers. Normal now opens every session. Manual is marked in the preview and lasts one take. Use Normal is one tap, including while waiting at the start. Without a barometer the pressure calibration dialog is gone. The camera details, including uncalibrated focus, stay in the report instead of an always-on warning.

All modes now require a distinct Record tap after framing the start. The former pause and 8-second automatic start have been removed. Skip only ends the check. A 2.5-second grace period covers slow sensors. With orientation but no gyro, changes in heading measure turn speed. The check requires a 100 ms dwell below or at 40°/s in each direction and points left or right towards gaps. Missing heading, no exposure readings, no preview data, auto-only control, Manual and a deliberate skip each have an explanation. Partial readings can still protect highlights. With no readings the fallback meters the chosen start. If sensor exposure data is unavailable the phone can lock its own auto exposure where supported.

Seven JVM survey tests cover every mode, both manual-control capabilities, a late sensor, a gyroless sweep, three timeouts, partial skip, cancel, turn speed and missing directions. A 10-second pause at 9/12 stayed in the sweep. All ready paths waited through 60 seconds and ignored a duplicate confirmation. A disconnected camera still needs a retry. Phone tests must confirm the turn cues follow the physical rotation and Record starts at the intended view. Revert the start commit after the logging and return changes to restore the previous workflow.

From `codex/field-test` at `6d37627`. Camera app only. No phone recordings were needed or opened.

**3 · Exposure and coverage.** The old sweep stopped at 9/12 headings and the old exposure could only go down from the middle view. All 12 are now required for a full result. Keep the existing highlight protection, then use spare ISO to lift the darkest direction towards 60/255 only when the brightness below the top 2.5% leaves headroom. The limit is taken across the sweep. A small lamp can occupy 2% without holding the whole room down.

The synthetic 50 Hz test runs actual luma planes through the analyser, room chooser and shutter calculation, then re-exposes them with a 2.2 gamma curve. With a ceiling lamp, dark wardrobe and window the earlier lamp limit implied ISO 1182 and about 41/255 on the dark side. Now ISO 2776 yielded 60/255. A brighter, wider window limited ISO to 1720 and the dark side to 48. A darker room with headroom used all 3200 and reached 53. All used 1/100 s and at most 2.22% white. All original exposure tests passed. This is a model, not a 2.5% guarantee on a real sensor. Already clipped detail, tone mapping and the available ISO limit matter. Recheck a window and dark furniture on the phone. Revert the exposure commit after its dependent start changes to undo.

---

# Field tests on codex/field-test

13 December 2026 · Based on `codex/realism` at `90e5cd3`. Local only. AR, training settings and room joining are unchanged.

**Ready to film.** Install [Namma Field](output/Namma-Field-0.8.0.apk) and use the [printable one-page test](output/pdf/Namma-Field-test.pdf) or [text instructions](docs/FIELD_TEST.md). The APK and PDF are local files in ignored output. Allow about 12 minutes to film. Closer pass is still the default. The side pass needs a phone comparison before it can be recommended.

**Labels need review.** The second check removed both wrong public labels on the two reserved scenes. It also missed real objects and allowed a duplicate in the wider test. The experiment is complete. Reliable retention on new rooms remains unproven.

## Automatic labels

**1 · Held-out result.** Code frozen in `5f9f7c2`, visual key in `cb5d2ee`, then scored without retuning. These counts are unique right names / wrong names / extra copies of the same object.

| Public data | Before | After |
|---|---|---|
| Kitchen, public pins | 0 / 1 / 0 | 0 / 0 / 0 |
| Bonsai, public pins | 0 / 1 / 0 | 0 / 0 / 0 |
| Kitchen, all groups diagnostic | 5 / 2 / 1 | 1 / 0 / 0 |
| Bonsai, all groups diagnostic | 5 / 6 / 1 | 2 / 0 / 1 |

Two false Desks removed, including one with 50 sightings. **No correct public pins were available to test preservation.** In the diagnostic the second check kept 3 of 10 distinct correct objects (socket, office chair and door), removed 8 of 8 wrong names and left two copies of that chair. It also kept the unscored possible printer. The genuine three-view staircase failed the additional geometry test. These diagnostic pins were already excluded before the new check, so these numbers are not a forecast for a new room. This is a strict filter with a real risk of losing good names. Review omissions before presenting. No change to the frozen decision.

On development Room the former 14 pins became five. A patch of floor labelled Stairs still fooled SigLIP but failed the new geometry rule. Door, Chair, TV, Clock and Power socket remained. Test from cached public OWLv2 detections and depth in `tests/field_labels.py` using `audit`, `score` and, separately, `additional`. The pictures and weights stay in ignored output. I used the public solved cameras with aligned depth, not a new training run. Revert the stair and verifier commits to recover the old labels.

**1 · Rules locked before opening either held-out audit.** A proposed staircase also needs three separated long tread edges and a consistent change in height across the box in two source views. Blank areas, lined flat floors and missing depth fail closed in tests. A flight with visible risers passes the synthetic test. The other names, majority threshold, duplicate rule and model stay fixed for both rooms. Run `tests/test_place_check.py`, `test_auto_places.py` and `test_place_evidence.py` (all passed). Revert this change to remove the extra stair check. Revert the earlier verifier commit as well to restore the previous public labels.

Frozen before scoring. Take up to three different source frames, preferring a new angle. Ask an independent SigLIP image classifier to compare the name with other objects, including pictures, shelves and containers. Require a margin of log(2) over the strongest alternative in a majority of crops. For same-class duplicates, check whether each 3D point projects into the other group's boxes in at least three quarters of views. Keep separate objects seen apart in one photo. No room names or exceptions in the rule. If verification fails, keep the suggestions in local review with a warning.

**1 · Human key before verifier scores.** Public Kitchen and Bonsai, 160 source frames each. Baseline proposed just one public pin per scene, both Desk. Kitchen group 6 shows the white plant stand. Bonsai 7 mixes the tree, a glimpse of the workstation and a small draped stand. Neither shows the named object clearly in two of the three boxes. I count both wrong (Bonsai borderline). Neither baseline had a duplicate or a clear correct public pin.

To measure losses as well, I also challenged the verifier with **all** initial groups in a separate replay. This bypasses the older publication filter for diagnosis only. Group numbers refer to local `groups.jpg`. Kitchen 0 bench, 2/4 same chair, 3 and 5 other chairs, 7 socket are correct. 1 and 6 are wrong. Bonsai 0 piano bench, 3/4 same office chair, 5 other chair, 8 door and 12 real stairs are correct. 1, 2, 6, 7, 9 and 11 are wrong (a storage box isn't a dustbin, a monitor isn't a projector screen). 10 looks like a printer but is too blurred to verify, so exclude it either way. No rule edits after the freeze.

**2 · Cost and fallback.** Local RTX 3050, cached weights, the project’s pinned Transformers 4.44.2 and Tokenizers 0.19.1. I timed just the extra stage including loading a new model, cropping, scoring and checking geometry, synchronising CUDA on both sides. Compared with skipping it, Kitchen added 42.33 s (40.85 s loading), Bonsai 10.86 s (10.31 s loading in the same process), and development Room with 14 candidates 35.77 s (33.71 s loading in a fresh process). Budget roughly 35–45 seconds for a fresh process on this laptop. Peak additional live GPU allocations were 953–959 MiB. Process resident memory rose by 765–890 MiB at peak, sampled every 20 ms. CPU and GPU figures are separate. The one-time 813 MB weight download, CUDA driver overhead and molab timing are outside this measurement. No extra load for zero candidates.

Import, model load and inference failures leave unchecked suggestions in `places/review.json`, issue a warning and allow the website to build without automatic pins. Both missing-weights and out-of-memory fault injections wrote valid empty venues and retained all three local suggestions. No Python exception handler can recover if the host itself kills the process. Check the places stage and its warning on the next fresh build. Revert this commit to undo the extended failure handling and tests.

## Camera and field test

**3 · Motion without step counters.** The old hint was disabled at zero steps. At 320 pixels wide the existing tracker now measures how differently nearby and farther features move. With no sensor input, actual Kotlin tracking on five 4.2-second synthetic pixel sequences recognised the sideways shift, ignored stillness, a uniform pan and perspective yaw, and gave no sideways credit for vertical movement. The app doesn't invent metres or step counts. A moving subject, a wide lens, smooth walls or uneven lighting can still mislead it. Try the pause and sidestep in the phone test. Revert the pass integration first and this tracker commit second to undo. All 53 Android tests passed including item 4’s matched exposures, which produced Usable at 2.5% and Usable with weak spots at 9%.

**4 · Recorded highlights.** The lock used to add a predicted overexposure message to every final finding, even if the exposure worked. Removed the metering predictions at the source. The light check still sets the exposure and preview still warns. A regression test feeds otherwise identical covered loops with 2.5% and 9% pure white. These are synthetic inputs, not a read of anyone’s private footage. Check the final verdict on the next phone take. Revert this commit to restore the lock predictions.

**5 · A choice for the last 40 seconds.** Closer pass remains selected on launch and for each new room. Settings offers Side views in its place. The same three coverage rings start the same 40 s timer. One buzz and a bar mark this pass. The phone prompts two slow steps, then asks for the other side when the image shows separation. A difficult window gets different instructions before and during filming. Clear footage now excludes samples above 3% white. The motion check runs even if step sensors stay silent. The report separates visual movement from a missing metric path. An inconclusive side pass gives a weak spot, never a forced retake by itself.

Automated identical walks reached Back to the start at the same time. Earlier movement alone didn't earn side credit. Both paths and the contrast cue passed the Android suite. Real walking, cue readability, equal elapsed time and haze improvement need the phone test. Leave Closer pass selected to opt out, or revert this commit after the matching SOP change.

**6 · One route and one set of limits.** Previously the SOP suggested a 5 s quarter turn, the video checker used 30°/s, and neither understood the optional pass. The [SOP](docs/CAPTURE_SOP.md), phone and `python -m namma capture-check` now use the same five steps, two choices, coverage targets, glare thresholds and motion limits. The checker uses the phone's recorded turn limit with a 20°/s fallback. Keep the original matching report next to each single video. Only a matching name, byte size and app record can supply timings, headings and return evidence. The checker independently measures the pictures. With no matching times it reports possible movement but gives no pass credit, since the first loop could have supplied it. Split files, renamed clips and reports missing from a folder can therefore need manual review. The phone also sees gyroscope and camera state, so scores can differ.

All five cross-checks and six encoded-video cases passed locally, including a fresh measurement of shifted textures, exclusion of early motion, valid and mismatched reports and missing coverage. No room joining code changed. The final offline Android build passed 53 tests with zero skipped. To undo, revert this alignment commit along with the pass integration for the earlier instructions.

**7 · Side-by-side install and one-page test.** Android SDK inspection verified application ID `com.rpk.nammacapture.field`, launcher name Namma Field, minimum Android 10, APK v2 signature and no network permission. The regular app and older preview keep their own IDs and folders. This build writes to `Download/NammaField`. I couldn't physically install it here. Use the same field APK for both takes. Keep the MP4 and JSON together. Compare 12 predetermined details at four reference views off both routes. Side views has to improve at least two difficult details with no loss elsewhere. Until then, select Closer pass. Keep the original recordings before removing the test app. Revert the field package commit to restore the old debug identity.

The APK is 58,939,342 bytes. SHA-256 `14b4c7b42d1cdae21374bd96d4a05c4b32a9feed18e991bdf3e427c78ebad010`. Rebuild offline from `capture-app` with `./gradlew --offline :app:testDebugUnitTest :app:assembleDebug`. The printable sheet was checked as one A4 page and visually inspected.

## Studio and viewer

**8 · File size at discovery.** Before, a file even one byte over the limit got as far as Build. Now its own row warns immediately, and Build stays locked until the selection is valid. No silent omission. The UI uses the driver’s byte limit including any local override. The four studio tests, video size guard and notebook check passed locally, including exactly 4 GB, +1 byte, a mixed selection and an override. No live account used. Revert this commit to move the check back to copy time only.

**9 · Training explanation.** I couldn't reproduce the 700-frame sentence in the current notebook source. That value still exists for old job compatibility. Advanced settings now explicitly describes new builds from the loaded configuration. Splitting is considered above 3,000 registered frames and, when scale is known, at least 25 m camera span. No training code or defaults changed. All five studio tests passed, including substitution of 1,234 and switching splitting off. Check the advanced panel in the next updated studio. Revert this commit to hide the guidance.

**10 · Viewer address.** Corrected the README from 5174 to 5173. I started the local dev script with strict port checking, saw Vite 6.4.5 serve 127.0.0.1 on 5173, then stopped it. Follow the printed address if the port is occupied. Reverting this documentation commit restores the old URL.

---

# Realism study on codex/realism

Starting at `astra` (`f64723a`). The earlier report follows below. AR is untouched.

**For the next unseen room** use the ordinary build on this branch. It picks an entrance by rendering the room, keeps that picture in place until walking is ready, and requires stronger evidence for suggested places. The production training settings are unchanged. No `sparse_preview` or extra optical-flow seeds. The full-size classroom experiment is on hold.

On the new phone visit, watch for a jump between the opening picture and the live room, step sideways and check a door, then compare the pins with the actual objects. Keep the original training settings for this check. No site was deployed. The proof pictures below are local test outputs and stay out of version control.

The three product commits are `566c1ca` for public labels, `31b67f9` for choosing the entrance and `61e9d91` for the handoff. Revert the handoff before the entrance if removing both. Tests and the parked experiment are separate.

## First picture through first step

The old viewer could expose the unready model between downloads. It also explicitly hid distant surfaces for up to 2.8 seconds after arriving. In a local reload I saw the altar go black even after waiting for the renderer. The new viewer shows a 1280 × 720 render from the chosen eye (77–157 kB across these rooms), starts the 3D camera there, waits for sorting and two stable frames with a six-second escape, and crossfades without erasing the far wall.

I repackaged the three published models locally and checked all three in the browser. The church kept its altar on initial entry and reload. The Common Room kept the rear wall and the table label. I stepped right in Classroom. The production viewer built and 92 tests passed. Local replays used `tests/opening_replay.py` and `tests/replay_site.py`. A fresh phone visit still needs checking. Revert the handoff commit to remove the preview, leaving the selected walking entrance in place.

## Full training length with depth, laptop resolution

**Keep the original recipe.** Even a large improvement to depth estimates did not make the walk visibly clearer. Here are the local pictures from the exported checkpoints. In each row the control is on the left, the experiment in the middle and the withheld photo on the right. Rows use the nearest, middle and farthest cameras by distance to training.

| Room after 30,000 steps | PSNR | SSIM | LPIPS | Opacity in front of measured surfaces | Pixels below half opacity |
|---|---:|---:|---:|---:|---:|
| [34 skipped photos](output/realism/depth-proof/interleaved.png) | 31.82 → 31.74 | .9602 → .9599 | .0295 → .0292 | .512% → .423% | 3.26% → 3.57% |
| [39 photos outside the training region](output/realism/depth-proof/outside.png) | 30.34 → 30.15 | .9398 → .9406 | .0371 → .0378 | .963% → .755% | 4.99% → 5.35% |

On [two unfilmed steps from the outside group](output/realism/depth-proof/outside-sideways.png), look left of the television. In [the skipped group](output/realism/depth-proof/interleaved-sideways.png), look past the plant at the right. The shelf still melts into the wall. The pictures compare the control on the left with local depth correction on the right. The cameras moved sideways by 35% of the median camera radius in each direction. No reference photograph exists at those positions.

The current pipeline aligns each relative depth map with one scale and offset in inverse depth. I tested whether different parts of an image have different residual errors. The candidate corrects small, smooth local differences where enough triangulated points agree. Sparse areas return towards the original fit. I used the existing Depth Anything V2 Small model in an isolated local installation, with no change to the shared Python environments.

In Room I hid one point in five in each frame before either fit. Of 311 frames, 310 passed the fit check after withholding points. The average frame's median absolute log depth error fell from .0209 to .0071. The fraction above .05 fell from 19.4% to 9.4%. Even using only one eighth of the remaining points to fit each map, that fraction fell from 19.8% to 13.6%. These points sample mostly textured regions and share the camera solve. They do not prove a clearer walk.

With whole patches withheld on an 8 × 8 grid, the fraction above .05 fell from 21.5% to 13.1%. The median improved on 299 of 311 frames.

I checked both fits at 30,000 steps on public Room using the same 238 training photos, 18,000 sparse seeds and a 50,000-point depth start. The laptop test used 336 × 224 images and normals, 960 × 640 depth inference input, and a 100,000-splat limit. The floor estimate, path carving, depth, normal and shape losses and fade schedule were on. Training took 892 and 922 seconds respectively. The shared camera solve used all frames. Held-out photos were excluded from colour and training losses. The experiment has no effect on ordinary builds. See `tests/depth_realism.py` and `tests/depth_views.py`.

I required at least a fifth less opacity in front of surfaces on the outside views. A loss worse than 0.1 dB, .002 SSIM or .005 LPIPS on either group or visible damage would disqualify it. Foreground opacity fell 21.6%, improving on 36/39 outside views. The improvement was only 0.21 percentage points in absolute terms. PSNR fell 0.19 dB, with just 10/39 wins. The candidate failed.

For each tracked point I measured the opacity accumulated before 80% of its triangulated distance along the camera axis. I interpolated 32 depth cuts over the middle 98% of measured depths, weighting each camera equally. Occluding edges can also register foreground. This is a test at trackable features, where the camera solve has support. A blank wall or a place missed by the walk can be much worse. A single paired trial on a small model cannot establish full-resolution performance or the cause of every smear.

## Looking for the haze in the finished models

I tried removing faint splats, nearby splats and broad splats, then shrinking or dimming the thickest ones. I used the actual published SPZ files, decoded once. They do not include the training history. The first column in each sheet is the unaltered model. Rows show the old entrance, a quarter turn left and a further two model units forward. The last view tests the renderer and may leave the walkable floor.

- [Classroom](output/realism/school/prune.png) loses the clock and mottles the windows when I drop everything under 45% opacity (third column). The board stays smeared.
- Cutting the middle axis off at 0.10 model units (second column) leaves 74% of the turned [Classroom](output/realism/school/large.png) view, 47% of [Common Room](output/realism/common/large.png) and 99% of [Church](output/realism/church/large.png) below half opacity, from about zero. Large splats carry much of the room itself.
- [Shrinking or dimming](output/realism/church/soft.png) trades coverage for contrast. [Near-camera filtering](output/realism/school/fog.png) also fails to restore the board.

I kept none of these filters. Replay with `tests/haze_replay.py` on the same directories as `tests/opening_replay.py`.

I also tested a more selective filter on the 30,000-step control. I reduced opacity only when at least four training cameras put a splat in front of the expected surface. Requiring zero supporting views flagged just 3 of 96,313 splats. Requiring four times as many objections as supporting views flagged 162 and lowered outside foreground opacity by only 1.6% relative. A simple majority flagged 1,732. That cut foreground opacity by 3.1% relative but cost 0.40 dB on skipped photos and 0.13 dB outside. The [same shelf still smears](output/realism/votes/majority/test/outside-sideways.png). Reproduce with `tests/free_space_replay.py DATASET CACHE BASE OUTPUT` after the depth control.

## Short-run evidence only

With the same 101,808 points, same 238 training views and a second seed at 3,000 steps, the larger starting radius improved 39 of 39 distant views. It reduced holes more reliably than it recovered fine detail. The effect shrank with training time. This is **not** a recommendation for 30,000 steps with depth.

| Room, 3,000 steps | PSNR before → after | SSIM before → after | Pixels below half opacity | PSNR wins |
|---|---:|---:|---:|---:|
| [Skipped frames](output/realism/long/interleaved-median.png) | 26.65 → 27.96 | .8706 → .8734 | 3.89% → 0.18% | 31/34 |
| [Outside training region](output/realism/long/outside-median.png) | 25.91 → 27.31 | .8633 → .8698 | 9.20% → 1.90% | 39/39 |

These are test photographs from Mip-NeRF 360 Room, kept locally. Left to right are control, candidate and untouched reference, then native centre crops. Sample selection uses distance to training, never the score. The mean nearest-camera distance was 0.050 in the skipped set and 0.117 outside, in units of median camera radius. The [farthest outside camera](output/realism/long/outside-farthest.png) was 0.198 away. I still see brown haze crossing the TV. Training took 333 versus 399 seconds on the RTX 3050. Gaussian count before export was identical at 283,617.

At 3,000 steps the perceptual difference was much smaller. LPIPS fell from .2454 to .2418 outside and .2778 to .2776 on skipped frames. In the [two sideways steps](output/realism/long/outside-sideways.png) from the median outside view, coverage increased from 91.6% to 100% and 94.2% to 99.1%. Left is the control. There is no photograph at either offset. Encoding and decoding the candidate through SPZ cost 0.09 dB outside and 0.11 dB on skipped frames. That check isolates the file format, excluding any browser differences.

## First walk, before inspecting the pipeline

- Church opened beside a smeared arch. I could pick out lamps and slats beyond melted pews. A dark hole was visible at the far end. Stepping and turning brought a translucent curtain across the doorway. Search sent me to a red doorway for a table tennis table it had seen in just three images.
- Classroom looked convincing across the desks. Stepping right kept the window frames sharp. Turning left and approaching the blackboard turned the board and clock to fog.
- Common Room briefly showed a black wall behind the table as the model filled in. The wall came back. The table edge and net held up much better than the door and window when seen from the side.

I want two independent checks. Can the model predict actual photographs taken beyond the training cameras, and how much of its detail survives the trip to the visitor? I will keep ordinary interleaved test views separate from a region withheld by camera position. The published church score uses different conditions and cannot say which stage failed here.

## Fewer guesses on the map

Three sightings used to be enough for a public destination. Route landmarks now require four. Other suggestions require six, rising to twelve for clusters of more than three matching fixtures within 12 scene units. Candidates that miss these checks stay in the builder's `places/review.json` with the frame and box for review. Hand edits are unaffected.

Replaying the published positions and counts through this decision cut Church from 15 pins to 5. All five podiums and the three-frame table dropped out. The two doors, two desks and one notice board still need visual verification. Common Room kept 3 of 3, including the 123-frame table. Classroom kept 4 of 6 including the projector and both doors, losing the printer and bin. A brief view of a real fixture can also disappear. This is a support check on existing results. I could not rerun OWLv2 here. Review the flagged frames in the next build. Both `tests/test_place_evidence.py` and `tests/test_auto_places.py` passed including viewer validation. Undo by reverting the public pin commit and rebuilding places and site.

## Start where the room holds together

The old picker checked three rays against the collision mesh. A clear line of sight could lead into blur. The new build also renders at the visitor's actual eye height and 68° field of view. It favours detail across many parts of the screen and checks coverage and central clearance. It needs a 20% gain after a distance penalty to change the opening. Starts must be reachable within an 8 m walk on the same level. No visitor download or live scoring. With no model checkpoint, or if scoring fails, the previous entrance remains available.

I replayed the three published SPZ files with gsplat. The comparison pictures are renders without UI. Replays use the decoded SPZ, while a new build uses the original checkpoint. The model stays the same between pictures. For a separate check I counted full-size Canny edge pixels at 1280 × 720 with thresholds 50 and 100. Edge density can also increase with clutter. Judge the framing in the pictures.

| Local replay, before on left | Views tried | Moved | Edge pixels before → after |
|---|---:|---:|---:|
| [Church test](output/realism/church/opening.png) | 48 | 3.0 m | 4.76% → 6.93% |
| [Classroom](output/realism/school/opening.png) | 184 | 3.0 m | 3.16% → 4.16% |
| [Common Room](output/realism/common/opening.png) | 56 | 4.6 m | 0.93% → 1.46% |

All three passed the original website packager and walking setup validator. Check a freshly built site on a phone. A narrow portrait frame can crop differently. Undo by reverting the opening commit and rebuilding site.

## Parked experiment, not part of a normal build

Do not run this for the new room. These are reproduction notes for a future full-size comparison only.

Use this checkout of `codex/realism` in a prepared molab GPU environment. Supply the team's full **classroom** capture as a local file. Run from the repo root. The runner needs its normal Pages credential supplied privately as the environment variable `CLOUDFLARE_API_TOKEN`. No login files, repository sync or Drive operations are part of this script.

```bash
.venv/bin/python scripts/realism_run.py /path/to/classroom.mp4 --publish-new
```

Budget 3–5 hours on the 96 GB machine for this one-room trial. This is an estimate from the brief's 90-minute build time and three training passes sharing one solve. Initial environment installation would add around 20–40 minutes. Outputs are under a fresh `output/realism-*` folder. The script compares two full training runs with real depth enabled, saves `pictures/` and both sets of per-frame scores, and records the decision in `result.json`. The last pass restores normal path coverage for the site. No public benchmark footage should ever be used with the publish flag.

The new training choice loses unless the distant group gains at least 0.30 dB and 0.003 SSIM, more than half its views gain PSNR, and the share of low-opacity pixels grows by at most 0.5 percentage points. Ordinary views may lose at most 0.10 dB and 0.002 SSIM. A failed threshold uses the control for the site. Even if it passes, reject the change if it smears the blackboard or furniture in the comparison pictures.

This creates a fresh static preview with packaged places and no live editing. The script does not have an update path. It requests a random new project, checks its identity and empty deployment history, and stops on conflicts or uncertain responses. Omit `--publish-new` to stay local. I tested the conflict handling with a fake service. I did not run molab or deploy. Undo by removing the runner commit. The earlier entrance and pin changes work independently.

## Testing the surface

I used the published Room dataset and the project's 30 s classroom sample. The test removes the outer eighth along the longest camera axis, including revisits. It takes every eighth remaining view as an ordinary holdout. The cameras and sparse geometry use the common solve. I require two training observations per seed and recompute colours from training pixels only. The solve itself used all frames. These short runs used no depth priors.

Changing only the initial Gaussian radius from 0.10 to 0.65 times local spacing on Room at 1,200 steps raised 34 interleaved views from 21.51 to 25.51 dB and 39 outside views from 21.35 to 24.82. All 73 improved. The [farthest view](output/realism/room/outside-farthest.png) recovers the pictures behind the television. Classroom improved from 20.08 to 21.92 and 12.71 to 13.34. The [middle outside view](output/realism/class/outside-median.png) is still a washout. These quick runs do not establish a full-training gain. The comparisons are local test evidence only. No public test images go into a demo or commit.

---

# Namma Space • results on astra

All changes are local, starting from `1053f9a`. No public site or cloud build changed. The most important result is the new camera mode for phones without ARCore. It worked on recorded images. **It still needs a real phone in the mapped room.**

## Try this first

**Under two minutes on the realme.** Use a site rebuilt with this code from the matching solved job, over HTTPS or localhost. In the room tap AR, allow the rear camera and face a distinctive tagged object. Wait for Visual match. Check the label points to the right object, then tap a distant label or search for one across the aisle. Tilt down, turn and take a few steps. Yellow arrows should turn along the free floor. Cover the lens for two seconds. The labels should go away, then return after you uncover it and hold steady. A wrong pin, a path through furniture, persistent stale markers or no recovery is a failed test. Older sites have no camera map. Nothing has been published.

**Which site to use.** Run the website stage with this viewer and the original job's solved cameras and images. A successful job reports a positive `ar_views` and includes `scene/ar.json` beside the updated `scene/scene.json`. Both Studio and the command-line build use this stage. The AR map must come from the same solve as the room. A viewer update alone can offer manual alignment using the visitor's last 3D position and heading. Copying a map from another reconstruction of the same room can put every label in the wrong place.

On the Linux builder the resume command is `.venv/bin/python -m namma run --job /path/to/the/original/job --until site`. It checks previous stage records and may repeat work if inputs or settings changed. Use a copy of the job and keep any hand-edited venue file before regenerating the site. Existing public links still serve the old code. The non-ARCore camera path is the one I changed. WebXR still uses its old route mode.

## What changed in the camera

The previous phone path had zero camera labels, zero floor arrows and one flat pointer gated by a route, Start and a compass reading. On a phone with only relative orientation that gate could stay closed. I cannot determine which condition failed on the realme.

Sensor AR now opens directly into the camera. A route and an absolute compass are no longer prerequisites. With a new camera map, the phone matches frames in a worker, then uses relative motion between fixes. Two agreeing estimates are required before showing a new position. If matching stops, labels disappear after 1.4 seconds with motion data or half a second without it. Search, taps, perspective floor arrows and the turn indicator use the same place IDs and walkable surface as the 3D viewer. The estimated state is labelled. Older builds need a viewer update and manual alignment or a regenerated website.

The website stage now turns up to 128 views into a camera map. Each landmark carries a 3D position from the reconstruction and 192 light/dark comparisons. The map for the public Room test was 2,766,175 bytes. Visual matching estimates the camera's position, direction and focal length and rejects matches that cluster in one patch. The old sensor path had no way to estimate the starting pose from the picture.

The full 90-view classroom map took 726,045 bytes or 329,824 bytes zipped. `tests/ar_package.py output/ar-class` verified the manifest, SHA-256 digest, file contents, archive and that a missing solve left the previous files intact. The camera map contains 3D points and binary descriptors. The camera feed stays on the device. Only users who open camera mode download the map. No new dependencies or services.

## How accurate was the camera overlay?

I calibrated 90 frames at 3 fps from our 30-second classroom clip. All 90 registered, with 0.79 px mean reprojection error. I withheld views from the camera map and compared the browser code's projections with projections from those solved poses. Labels use test rays at two depths, arrows use the actual six corners of each floor chevron at four distances on a level test plane. Errors below are angles at the lens, in degrees. They exclude hidden frames. The previous viewer drew neither kind of marker, so there is no previous angular error to compare. The same reconstruction provided geometry and reference poses, so this tests image alignment, not the survey accuracy of a tag, floor or building.

| Query | Shown | Upper and centre labels, median / 90th / worst | Arrow median / 90th / worst |
| --- | --- | --- | --- |
| Classroom, every eighth view repeated to test a stationary hold | 9/12 | 0.067 / 0.236 / 0.703 | 0.041 / 0.185 / 0.511 |
| Same with 10% cut from each side and brighter pixels | 8/12 | 0.123 / 0.531 / 1.483 | 0.062 / 0.517 / 1.641 |
| Nine four-frame walking sequences, no motion sensors | 21/36 | 0.106 / 0.347 / 1.833 | 0.058 / 0.273 / 1.856 |
| Simulated portrait, stationary | 8/12 | 0.136 / 0.392 / 0.783 | 0.065 / 0.252 / 1.361 |
| Simulated portrait, walking | 11/36 | 0.154 / 0.640 / 1.579 | 0.105 / 0.435 / 1.812 |
| Public Room test, same stationary procedure | 37/39 | 0.075 / 0.267 / 0.784 | 0.052 / 0.208 / 0.622 |
| Wrong room, public queries against classroom | 0/39 | no false fixes observed | none drawn |

The replay calls the same projector used on screen. It compares those pixels with an independent projection from the reference cameras. The label column tests a row at image centre and one 15% of the frame height above it. Two extra rows below centre had worst-case errors of 1.884° on the classroom walk and 1.827° on the simulated portrait walk. These errors do not include the location error of an automatic tag. When a tag was placed on the wrong door during reconstruction the camera cannot repair that mistake.

Initially the stationary matcher accepted all 12 classroom views, including one with 8.39° label error. I raised the minimum to 20 matching landmarks. In motion, the first tracker showed 23 frames but one lens estimate jumped 18% and the worst label missed by 6.08°. Rejecting lens changes above 7% and hiding on a missed fix without motion data cut this to 1.83°. In nine short sequences nine first frames must wait for agreement, leaving 21 of 27 subsequent frames shown. All 504 expected arrow vertices on those frames projected. This replay doesn't simulate real sensor timing, hand shake, changing lenses, a different day's light or walking between video frames.

To repeat, run `PYTHONPATH=. ~/namma-test/lab/bin/python tests/ar_classroom.py output/solve` in WSL with a fresh output path. Use the same Python prefix for `tests/ar_views.py output/solve output/held` and `tests/ar_views.py output/solve output/moving --walk`. Run `node viewer/scripts/ar-replay.mjs output/held`, then with `--stress`, then with `output/moving`. A new global solve may vary. For the public test replace the dataset with the benchmark Room dataset and pass its replay folder to the classroom command as `--other=output/ar-room`.

**Upright phone overlap.** The DSLR clip is wide. I resampled it to a 252 × 448 upright view with a wider lens (360 px focal length), repeating the edge pixels outside the actual image. This simulates restricted overlap. It cannot supply genuine camera detail above and below. The regular matcher showed 5 of 12 stationary classroom views. A second pass through the central band, only when portrait matching fails, brought this to 8 of 12. Median and 90th percentile label errors were 0.136° and 0.392°, chevrons 0.065° and 0.252°. The portrait walk was harder, with only 11 of 36 frames displayed. Wrong-room matches remained 0 of 39. Use `--portrait` with the replay commands. When the phone struggles to match, pause and try landscape. Realme performance and recovery under motion remain open.

## Where the arrows go

On the three local scenes, 14 of 15 tagged places had a route from the entrance. Now all 15 do. In the common room, the nearest walkable polygon to the table tennis tag was on top of the table, disconnected from the floor. The new 2.17 m route ends beside the table, with an unobstructed view. The tag stays on the table. Only object categories can use this fallback. The camera checks from the visitor's location. Guided 3D walks can stop a little earlier and turn toward the tag. A blocked approach gets a warning. I would check both automatic door tags in the new classroom by eye, particularly Door 2.

`node viewer/scripts/ar-routes.mjs data/scene-library/common-room-366 data/scene-library/classroom-new-pipeline data/scene-library/classroom` rebuilt navigation from the collision meshes. At a test lens height of 1.08 m the first camera floor lookup found 79 of 114 samples. Trying plausible phone heights found all 114. Straight-line interpolation between route corners missed the mesh vertically by up to 15.5 cm. Each chevron now takes its centre height from that mesh. These are mesh coordinates, not measurements against the real floor. Test by searching for the table and approaching from the other side.

With our classroom frame fed through a browser video stream I saw two test pins at 390 × 844, tapped one and saw a 4.4 m sign and yellow chevrons, also at 844 × 390. Search worked and Exit AR ended the video track. This used a fixed simulated orientation, a test path and no obstructions. It verifies the UI only. In a background preview throttled to one frame per second, the overlay without motion data can disappear before repaint. I kept the short timeout.

## Getting into AR on a phone

At 390 × 844, the venue name overlapped the toolbar. The Door 2 card covered most of AR. With camera mode available the route sign showed **zero** words of its instruction and no distance. Now the launcher has its own space beside search. The whole instruction and distance fit at both 390 × 844 and 320 × 650. The venue name remains on the map. The new classroom entrance faced 88° away from the first leg. Instead of announcing “Bear left in 6 m” immediately, the sign said “Turn right now”, followed by the 12 m total and time estimate. The future bend remains in the steps. The common-room search for “ping pong” led to an enabled Directions button and 2.2 m to a viewing spot. These checks used a browser, with sensor mode forced. Check that the phone's keyboard leaves the search results usable.

## Undoing the viewer changes

Each command below is local. For the entire series, revert from the top of this list down. Some later changes depend on the earlier camera code.

* `git revert 348f784` restores the former phone layout and first instruction.
* `git revert 6e41650` removes the extra portrait match attempt.
* `git revert dd4a96a` restores the old approach to tagged objects, guided arrivals and floor lookup.
* `git revert 50612fa` removes the archive check and inlines camera map packaging.
* `git revert 96ef0d8` restores the looser tracker and removes the moving replay.
* `git revert 9a7ea36` restores the old camera UI.
* `git revert 95e5fbe` removes the visual map and solver.
* `git revert 0c49816` removes camera projection and its tests.

## Studio

Undo the camera status line with `git revert 31dfb2f`.

* Previously, an older site, a site with automatic positioning and a site with manual alignment could all show the same walking information. Now the result tells you which one you have, immediately below the download. In four test jobs the new line distinguished a 90-view map, manual mode, a missing map record and a free-flight build. Only the first said “AR map included”. The download still comes first. Check that the number under the button matches the original build's reference-view count. This checks the saved build record, not a live phone.
* Studio sample, 1280 × 720. Download moved from y = 2,352 to 305. On a clean start Connect moved from 545 to 244 and Find videos from 861 to 487. I selected two local dummy files in walk order. Build appeared only after selection. I did not start an install or connect cloud services. Check the first screen on the next ordinary session. Undo with `git revert 442357b`.
* The same sample's old training record read 6,418 splats, 13.5 dB and 0.952 SSIM. Before, Studio showed 0.00 M, 0.0 dB and 0.000. Now the expanded panel shows the recorded metrics and stayed open across refresh. Check a finished job after reopening. Undo with `git revert d846267`.

## Capture

Undo the default retake and interrupted-file verdict with `git revert 78d4ab2`.

When the view loses trackable detail for 1.5 seconds, the left rail shows the last clear view. Move back until the phone sees the same detail twice. The prompt clears after a match, Skip or 15 seconds. The image stays in memory. I hid the rolling score while the missing overlap still needs attention.

I replayed 300 real classroom frames at 10 Hz. At six points I simulated two seconds of covered lens, six seconds of different classroom footage and then rejoining the original view. Before, 0 of 6 had a return image and four said “Looking good” at 100% on the unrelated stretch. Now the image stayed for 6 of 6 gaps, all six returns matched, none of the unrelated stretches matched and the uninterrupted clip produced 0 prompts in 300 frames. My first attempt only recognized two returns. Comparing directly with the saved view, independently of the flow across the cut, fixed the other four. The Android unit tests passed 47/47 with the real replay enabled. It needs a phone check for heat, timing and legibility. Film a textured place, cover the lens for two seconds and point back to the thumbnail. A different view should never say “View matched”.

* To undo the return guide, revert `b44a4a2`. The replay procedure is in [Capture results](capture-app/RESULTS.md).
* After a poor take the main action used to delete its video immediately. **Keep and film again** now suggests a new name such as `R09_Hall_take2`. Deletion takes two deliberate taps under Saved on this phone. A second retake advances to `_take3`, including for names at the 60-character limit. Keep only the intended take in a build.
* The old verdict discarded the recorder error whenever there was any saved file. In four tests with a perfect analysis score and a partial file, all four interruption reasons now force a re-film warning. A clean stop still passes. On the phone, background a throwaway recording and check for an interruption warning. Retry it and verify that the first file remains. I could test the verdict logic here, but Android file management and screen layout need the device.
* The [preview APK](capture-app/app/build/outputs/apk/debug/app-debug.apk) built successfully. Its metadata says `com.rpk.nammacapture.preview`, version `0.8.0-preview`. Before, both builds had the same ID. This one saves to `Download/NammaCapturePreview` and should install beside the regular app. All 49 Android tests passed with zero skips. Actual side-by-side installation still needs the phone. Undo the separate ID and folder with `git revert 1a5a7c7`.

## First visit, before reading the project notes

* Classroom. The fans, desk edges and light on the benches made a convincing first impression. I had to wait for the 17.1 MB download and then the floor before I could even search. I chose Door 2. The first cue told me to bear left in six metres while the route went right. The walk passed through a cloudy patch and ended looking into a blur beside a window. The label said five sightings. I wanted to see one of them. At 390 × 844 the title ran into Tag places and the turn card read “Arrive at…” with the distance cut off.
* Common room. The table tennis table was the first thing I recognised. After walking and turning to face a door, I tried to find my way back. Both doors had distances. The table had 123 sightings and “No route”.
* Studio. In a 1280 × 720 window the louder, earlier button was the one I was advised to skip. The sample was finished but the first thing I saw was setup. The download started 2,352 pixels down the page. I would have worried that I needed to reinstall something to get my result.
* Capture. No phone or emulator image here, so I walked through the Compose screen content. The return guide gives me a place I can recognise. An alarm asks me to film “this part” again but I lose that moment when I stop. On a bad take the first action is destructive.

## Verification limits

* All 90 viewer tests passed with `node --test --test-concurrency=1` in `viewer`. The normal production build passed through the floor-routing changes. A later rebuild after the portrait and narrow-screen changes exhausted Windows virtual memory. A separate Vite check compiled the final source with a 196 MB Node heap by copying the prebuilt renderer and its three workers intact. I verified those files byte for byte, the entry script and the 6.66 KB AR worker reference. This check is under ignored `viewer/output/verified`. The usual production build remains unchanged. Rebuild from source on the Linux builder before using the site.
* All three Studio tests passed on Windows with an empty module standing in for the unused Linux file-lock import. No locking, backup or online operation ran. The Linux rerun stalled when Windows could not start the WSL relay. The earlier screen checks ran against the local notebook with updates disabled. No install, cloud job, publication or phone installation took place.
* My local preview test used the same camera map generator and matcher as the pipeline. I did not run a new full training job through deployment. The old preview pages on the web have neither this viewer nor these maps.

## What didn't work and what is still open

* I tried pooling more views when a single match was weak. Coverage rose to 12/12 on the cropped, brightened classroom replay but one label missed by 7.96°. I dropped it.
* The first incremental classroom calibration registered only 9 of 90 images. Global mapping gave the full sequence. The accuracy figures above are conditional on the global reference.
* I parked unfinished work on `codex/before-ar` at `24e0221` when AR became the priority. The experimental GPU loss is still there. I have no verified training speed or picture-quality gain to claim.
* My next experiment would carry matched corners between full camera solves using short optical-flow tracks. I would test it on a second phone walking off the original path, with measured floor marks and tags. The target is better coverage on turns without raising the worst visible error.

## Realism follow-up

Better point depths, uniform splat filters and multi-camera filtering all failed the visual test. Wider starting radii remain a short-run result. The strongest next experiment would use a second, sideways pass through one unfamiliar room. Keep half of that pass as independent test photos. Compare a single walk against a walk of the same length and frame count that trades repeated angles for side views. If the second build still melts the same shelf or wall on the withheld pass, additional camera coverage alone is an insufficient explanation.

## Field test follow-up

The current [two-take test](docs/FIELD_TEST.md) supersedes the earlier proposal above. Save separate reference photos and use the whole pass for building. The camera check can recognise relative image motion but cannot identify the intended detail or measure the route in metres.

The frozen verifier was too selective in the wider test and the duplicate check missed a chair split between its seat and legs. A good next experiment would give a builder the three highlighted source photos for each withheld name and let them restore a correct one in a single tap. Measure recovered correct labels and review time on fresh scenes. Preserve these two scenes as test evidence, without tuning on them.

## AR follow-up on codex/ar-anchor

The first attempt at combining reference views on every weak image increased the worst landscape pin error on the classroom from 2.39 to 4.87 cm in XR and from 2.89 to 6.41 cm in Camera AR. I kept it only for the separate portrait crop with a stronger check. A floor ring alone still cannot tell which wall the phone faces. A fallback estimate deliberately withholds object pins. This laptop cannot establish Android camera texture access or orientation, real floor discovery time, heat, keyboard behaviour in an immersive session, or field accuracy. The brief rules out deploying here, so the live service and crossing between two real rooms remain untested.

The strongest next experiment is to compare the scale of the reconstruction with a measured two-metre phone walk using several confirmed visual poses. The moving replay spans only 0.39–0.69 simulated metres per sequence. That is too short to separate a scale error from tracking noise. I left the room scale unchanged. If a longer measured walk shows a repeatable scale mismatch, test a temporary scale correction on a separate return walk and reject it if the beacon drifts further.

## Camera follow-up

The first attempt at warning priority hid two of six recovery confirmations in the classroom replay. Putting the correction into the confirmation brought it back to six of six. The initial sustained glare check also left a moment of false praise. The first-frame regression test caught that.

The largest remaining uncertainty is the true brightness of a window that is already white during preview. One experiment for a future phone build would be to take a second, darker meter reading only in clipped directions and measure whether this saves dark detail without increasing peak white or slowing the sweep. No extra exposure is taken by this build.
