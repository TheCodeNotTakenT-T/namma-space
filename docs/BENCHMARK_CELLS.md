# Room benchmark on molab: two cells to paste

For calibration only (the Mip-NeRF 360 room is a public dataset: never part of a submission). Run it when no build
is running. It downloads about 320 MB, then trains the room twice, about 20 minutes each: the plain gsplat recipe,
then ours. Published gsplat scores for the same protocol: 31.2-32.4 dB.

In the notebook's edit view, add a cell at the bottom (the + under the last cell), paste the first block and run it;
add a second cell, paste the second block and run it. Press **Run the room benchmark** once.

```python
import subprocess as _sp
from pathlib import Path as _P

def _start(value):
    if _P("/opt/namma-bench.log").exists():  # once per machine: a second press does not start it twice
        return value
    _sp.Popen("cd /opt/namma-space && for v in plain ours; do .venv/bin/python -m namma benchmark --scene room --variant $v; done",
              shell=True, stdout=open("/opt/namma-bench.log", "w"), stderr=_sp.STDOUT, start_new_session=True)
    return value + 1

bench_start = mo.ui.button(label="Run the room benchmark", on_click=_start, value=0)
bench_tick = mo.ui.refresh(default_interval="30s")
mo.hstack([bench_start, bench_tick], justify="start")
```

```python
bench_tick, bench_start
_log = __import__("pathlib").Path("/opt/namma-bench.log")
mo.plain_text("\n".join(_log.read_text(errors="replace").splitlines()[-25:]) if _log.exists() else "Not started yet.")
```

The last lines of the log end with, for each variant:

    benchmark room (plain): held-out PSNR ... dB, SSIM ..., LPIPS ... over 39 photos, ...
    published gsplat on room: 31.23 dB (default strategy), 32.4 dB (MCMC, 3M Gaussians), 31.75 dB (gsplat benchmark page)
