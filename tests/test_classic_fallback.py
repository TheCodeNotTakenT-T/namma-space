"""MCMC that does not converge falls back to classic 3DGS densification in the same train stage (33-min multi-room walk, 10 Dec:
MCMC collapsed at 15.8 dB three ways, classic 3DGS held 21.5 dB). No GPU: the trainer is replaced.

    python tests/test_classic_fallback.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma import pipeline, trainer  # noqa: E402
from namma.config import Config  # noqa: E402
from namma.workspace import Workspace  # noqa: E402

calls = []


def fake_run(ws, cfg, on_checkpoint=None, on_saved=None):
    calls.append(cfg.train.strategy)
    if cfg.train.strategy == "mcmc" and fake_run.fail:
        (ws.train / "ckpt_002500.pt").write_text("mcmc state")
        raise RuntimeError("Training did not converge (held-out PSNR 15.8 dB, scene scale 1.79). Check ...")
    assert not (ws.train / "ckpt_002500.pt").exists(), "classic training must not see MCMC checkpoints"
    return {"psnr": 21.5, "strategy": cfg.train.strategy, "max_gaussians": cfg.train.max_gaussians}


def workspace():
    ws = Workspace(Path(tempfile.mkdtemp()) / "job")
    ws.train.mkdir(parents=True, exist_ok=True)
    return ws


def main():
    real = trainer.run
    trainer.run = fake_run
    try:
        cfg = Config()
        cfg.train.cap_max = 3_000_000

        fake_run.fail, ws = True, workspace()
        result = pipeline._stage(ws, cfg, "train")
        assert calls == ["mcmc", "default"], calls
        assert result["strategy"] == "default" and result["max_gaussians"] == 3_000_000, result
        assert (ws.train / pipeline.CLASSIC_FALLBACK).exists()
        assert cfg.train.strategy == "mcmc", "the job's own settings are not changed"

        calls.clear()  # a resumed stage (after a molab reset) goes straight to classic training
        result = pipeline._stage(ws, cfg, "train")
        assert calls == ["default"], calls

        calls.clear()  # the person chose to keep the soft MCMC result: no fallback
        ws = workspace()
        (ws.train / "keep-low-score").write_text("")
        try:
            pipeline._stage(ws, cfg, "train")
            raise AssertionError("expected the MCMC error")
        except RuntimeError as error:
            assert "did not converge" in str(error)
        assert calls == ["mcmc"], calls

        calls.clear()  # a converging MCMC run is left alone
        fake_run.fail, ws = False, workspace()
        assert pipeline._stage(ws, cfg, "train")["strategy"] == "mcmc" and calls == ["mcmc"]
    finally:
        trainer.run = real
    print("classic fallback: OK")


if __name__ == "__main__":
    main()
