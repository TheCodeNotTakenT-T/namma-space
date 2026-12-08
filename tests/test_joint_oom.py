"""The joint pass of a space trained in parts falls back to the parts when it runs out of GPU memory (no GPU):

    python tests/test_joint_oom.py
"""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from namma import trainer as T  # noqa: E402


class Log:
    def __init__(self):
        self.lines = []

    def log(self, line):
        self.lines.append(line)


class Stub:
    splats = optimizers = strategy_state = "in use"


def main():
    real = T.optimise
    try:
        T.optimise = lambda *a, **k: ([{"pass": "all parts together", "step": 2500}], None)
        history, ws = [], Log()
        assert T._joint_pass(Stub(), ws, history, 6) is True
        assert history == [{"pass": "all parts together", "step": 2500}] and not ws.lines

        def oom(*a, **k):
            raise torch.cuda.OutOfMemoryError("CUDA out of memory. Tried to allocate 17.79 GiB. GPU 0 has ...")

        T.optimise = oom
        trainer, history, ws = Stub(), [], Log()
        assert T._joint_pass(trainer, ws, history, 6) is False
        assert trainer.splats is None and trainer.optimizers is None
        assert history == [{"pass": "all parts together", "out_of_memory": True}]
        assert len(ws.lines) == 1 and "Tried to allocate 17.79 GiB" not in ws.lines[0] and "out of GPU memory" in ws.lines[0]

        def other(*a, **k):
            raise ValueError("not a memory problem")

        T.optimise = other
        try:
            T._joint_pass(Stub(), Log(), [], 6)
        except ValueError:
            pass
        else:
            raise AssertionError("other errors must still fail the build")
    finally:
        T.optimise = real
    print("joint pass out-of-memory fallback: OK")


if __name__ == "__main__":
    main()
