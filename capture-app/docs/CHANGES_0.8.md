# 0.8.0 (12 Dec 2026)

From take R09 (7:36, 892 frames, all placed by the camera solve). The footage was steady and sharp, but the side towards
the window was washed out in the video and soft in the model.

| What R09 showed | Change |
|---|---|
| Exposure was metered on the first view only. The first 10 s had no pure white, while the window side had 4-9% of every frame | **Light check** before every take: one slow turn, then one exposure for the whole room (`RoomLight.kt`) |
| 24% of the take had more than 3% pure white, and the verdict (98) said nothing: it only looked at the typical frame | "Washed-out highlights in N% of the take", with what to do |
| Doors and windows were filmed only from across the room | "Now a closer pass" for 40 s once the room is covered |
| Shutter 1/120 s (60 Hz lights) in a 50 Hz country: the phone names the flicker wrongly | The mains frequency follows the phone's country |
| The pedometer chip's step event stayed at 0 for the whole walk | Its running count is read too, and "Take a few steps" needs a chip that counts |

Not yet filmed with: the light check is tested on synthetic rooms (`RoomLightTest`), not on a phone.
