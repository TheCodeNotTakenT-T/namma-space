## Capture

The first walkthrough is in [FIRST_LOOK.md](FIRST_LOOK.md). I considered showing a still at the end, marking bright areas as they happen and helping the walker go back to a lost view during the take. The third option gives them a chance to repair the same continuous walk before leaving.

The test uses 300 frames from the bundled classroom clip, at 10 checks per second. At six points I simulate a covered lens for two seconds, then show a different stretch of that clip for six seconds before returning to the next frames of the original view. The untouched clip is a check for needless prompts. There is no device here to test camera timing, heat or the actual Android layout.

On the old coach 0/6 gaps offered a view to return to. Four showed “Looking good” at 100% six seconds into unrelated footage. The first recovery prototype retained all six views but only matched two returns. Comparing with the saved image even when the previous frame had little overlap, at most five times a second, matched 6/6. No wrong returns in six trials, no prompts on the 300 untouched frames. The return still requires two matches of at least 25 points each. The strongest individual unrelated frame scored 24.

From the project root prepare the ignored test pixels with `PYTHONPATH=. ~/namma-test/lab/bin/python capture-app/tools/classroom_frames.py` in WSL. In capture-app run `.\gradlew.bat :app:testDebugUnitTest --rerun-tasks` in PowerShell. The replay skips without the pixels.
