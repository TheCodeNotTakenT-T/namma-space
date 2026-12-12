# Namma Capture (rpk)

An Android camera app with one job: record indoor walkthrough videos that the
[Namma Space](../README.md) reconstruction pipeline turns into a walkable 3D model, and tell the person
filming, while they film, when the footage is going wrong and how to fix it. Nobody should wait hours for a build to
learn the video was bad.

Kotlin · Jetpack Compose · Camera2 · Android 10+ (minSdk 29) · fully offline · landscape only

## Filming a room

1. Switch on the lights, draw curtains on bright windows, stop ceiling fans.
2. Press record and turn slowly once around. This is the **light check**: the app reads how bright every side of the room
   is and picks one exposure for all of it. Press record again to skip it.
3. Face where you want to start and hold steady. The app locks exposure, white balance and focus, then records.
4. Follow the one line at the bottom: the walls at eye level, the floor at a slant, the wall-ceiling line, a closer pass
   along doors, windows and furniture, then back to where you started.
5. Read the verdict before you leave the room. A take that needs filming again says so there.

## What it records

| | |
|---|---|
| Container / codec | MP4, H.264 High@4.1 (HEVC selectable in `CaptureSpec`) |
| Video | 1920×1080 landscape, 30 fps constant (AE target range 30–30, fixed frame duration when manual), SDR (`DynamicRangeProfiles.STANDARD`) |
| Bitrate | 25 Mbps |
| File size | rolls over seamlessly before 3.8 GB: `R01_Room.mp4`, `R01_Room_p02.mp4`, … (name order = walking order, as the pipeline joins them) |
| Lens | the main 1× lens, pinned: a standalone camera, else the physical main lens of a logical multi-camera, else the logical camera at zoom 1.0 with lens switches detected |
| Locks | exposure (manual, chosen for the whole room by the light check and limited by the **Light** setting: Normal = one flicker period, 1/100 s at 50 Hz, ISO ≤ 3200; Dim room = up to 1/50 s; Very dim = up to 1/50 s, ISO ≤ 6400; Manual = flicker-safe shutter + ISO chosen by hand; else AE lock), white balance (manual gains when supported, else AWB lock), focus (AF off at the settled distance, never nearer than 2.2 m), all applied before the first frame |
| Off | electronic/preview stabilisation, distortion correction, scene modes, effects, HDR. Optical stabilisation stays on (no frame warping) |
| Never | re-encoding or downscaling after recording; the MP4 MediaRecorder writes is the file you upload |

Video, timeline and report go to `Download/NammaCapture/<clip>/`. The running `capture_log.csv` is one directory up.
The debug build installs alongside the regular app as **Namma Capture Preview**, with a separate
`Download/NammaCapturePreview/` folder and its own permissions and settings.

## What it watches

Every analysed frame (~10–15/s, from a small YUV stream) is measured the way `namma/frames.py` and
`namma/capture_check.py` measure footage, so the app and the pipeline agree:

| Live check | Signal | Limit (source) |
|---|---|---|
| Blur | √(var Laplacian · mean Sobel²) vs. the last 5 s | < 60 % (capture_check) |
| Turning too fast | gyroscope + image flow × field of view | > 2.2 × the target (≈ 19°/s at 1/100 s) |
| Turning a little fast | predicted smear: rate × shutter × focal length | > 2 px at 1080p (target ≈ 9°/s at 1/100 s) |
| Plain surface | Shi-Tomasi corners at 320 px | < 25 (capture_check) |
| Losing overlap | corners still tracked (forward-backward LK) | < 50 % |
| No usable frames | time since a frame with no blur, smear, shake, plain view or lost tracking | > 1 s (frames.py picks ≥ 2/s) |
| Brightness jump | Δ > 0.5 stop in 0.5 s while turning < 12°/s, only when exposure is not manually locked | capture_check |
| Shaky / tilted | gyro jitter RMS / roll | > 14°/s / > 12° |
| Below eye level | barometer height vs. the start (if the phone has one) | > 45 % of the take |
| Lock lost / lens switched / dropped frames | capture results | any |
| Dark / blown out | median luma / white share | < 55 (< 30: re-film) / > 5 %, or > 3 % in over a tenth of the take |

Before recording, the preview predicts how bright the locked video will be (the preview's auto exposure can brighten a
dim room far past what 1/100 s at ISO 3200 can) and says "Too dark to film" when it would come out below 30/255.

**Light check.** The video is filmed at one locked exposure, so it has to suit every side of the room. Metering only the
first view once locked a take for the dark side: up to 9% of every frame towards the window came out pure white, and the
model had no detail there. While you turn around, the app notes for 12 directions how bright the view is and how much
light it takes before its highlights clip. It then exposes for the middle of the room, and goes up to about one stop
darker if that keeps the bright side, never so dark that the room or its darkest corner is lost. A window far brighter than
the room still washes out; the report then says so. (`RoomLight.kt`, `locks.room_light` in the report.)

Coverage: a dial of 12 compass directions × 3 tilt bands (floor at a slant, eye level, wall–ceiling line) fills as
good footage is filmed. **Doorway** marks a pause that must hold steady 2.5 s. **Loop closure**: the starting view is
remembered (BRIEF descriptors); pressing stop with the loop open offers to guide the walk back, showing the start view
faintly over the preview until it matches.

**Quality %** = share of the last 5 s that is keyframe-worthy; the whole take's share is shown under it.

**Verdict** at stop: **Usable**, **Usable with weak spots** (each with times and a fix) or **Re-film needed** (lock lost, median brightness < 30,
> 15 % blurred or turning too fast, > 30 % plain surfaces, > 3 brightness jumps, < 60 % usable, < 10 s).

## Settings in the app

The **settings pill** (top right, before a take) opens:

- **Light**: Normal (recommended), Dim room, Very dim, or Manual (1/250 s daylight-only, 1/100 s or 1/50 s, ISO 400–6400).
  Every shutter offered is flicker-safe (whole mains periods). The turn-speed target follows the chosen shutter (a quarter
  turn in ~10 s at 1/100 s, ~20 s at 1/50 s). In the dim modes a dark take is a minor finding, not a re-film.
- **Video**: 1080p (recommended) or 4K (only offered when the main lens records 3840×2160 at 30 fps; 60 Mbps; falls back
  to 1080p by itself if the phone refuses it).
- **Debug**: the live numbers overlay.

The choice is saved, fixed for the whole take, and written to the report (`locks.light_setting`, `video.width`).

## Settings in code

**Every number lives in one file: [`settings/Settings.kt`](app/src/main/java/com/rpk/nammacapture/settings/Settings.kt).**
`CaptureSpec` holds what is recorded and how the camera locks (resolution, bitrate, file size, shutter, ISO, focus,
main-lens window, free-space floor); `Rules` holds every live threshold (turning speed, blur, motion-blur prediction,
detail, brightness, moving things, tilt, height, steps, coverage, doorways, verdict). Change a value and rebuild.

## Code map

| Path | |
|---|---|
| `settings/Settings.kt` | every number the app uses |
| `camera/MainCameraPicker.kt` | finds the main 1× lens (equivalent focal ≈ 26 mm) |
| `camera/CameraController.kt` | Camera2 session, locks, MediaRecorder on a persistent surface, file rollover, lock monitoring |
| `camera/VideoFileSink.kt` | MediaStore output files |
| `camera/RoomLight.kt` | the light check: one exposure for the whole room |
| `camera/ExposureMath.kt` | shutter and ISO from the light, the flicker of the lights and the Light setting |
| `analysis/FrameAnalyzer.kt` | sharpness, corners, pyramidal Lucas-Kanade flow (pure Kotlin) |
| `analysis/Brief.kt` | binary descriptors for recognising the starting view |
| `sensors/MotionTracker.kt` | rotation vector, gyroscope, barometer |
| `quality/QualityMonitor.kt` | live coaching, score, coverage, verdict |
| `quality/ReportWriter.kt` | JSON report and capture_log.csv |
| `ui/` | Compose screens |

## Build

Needs JDK 17 and the Android SDK (platform 36), or just open this folder in Android Studio. On Linux and macOS use
`./gradlew`.

```
gradlew.bat :app:assembleDebug        # app/build/outputs/apk/debug/app-debug.apk
gradlew.bat :app:testDebugUnitTest    # analysis checks on synthetic frames
```

## Licences

Shipped: AndroidX / Jetpack Compose only (Apache-2.0). No native libraries, no model weights, no network permission
(the manifest strips INTERNET even if a library asks). Test-only: JUnit 4 (EPL-1.0), not in the APK. BRIEF and
Lucas-Kanade are implemented here from the published methods.

ARCore is not used. It can be added later as an optional extra on phones that have it, never as a requirement.
