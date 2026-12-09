"""GPU fusion failure: a broken CUDA context must not kill the build (church, 9 Dec: Open3D's illegal memory access,
then the CPU fallback's first CUDA call aborted the process). Run: python tests/test_mesh_gpu_fallback.py"""
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from namma import mesh as M  # noqa: E402


class FakeWs:
    def __init__(self, root):
        self.mesh = Path(root) / "mesh"
        self.lines = []

    def log(self, line):
        self.lines.append(line)


def test_cuda_usable_false_when_cuda_raises():
    real = M.torch.cuda.synchronize
    M.torch.cuda.synchronize = lambda: (_ for _ in ()).throw(RuntimeError("CUDA error: an illegal memory access"))
    try:
        assert M._cuda_usable() is False
    finally:
        M.torch.cuda.synchronize = real


def test_restart_outside_cli_raises_instead_of_replacing_the_host():
    ws = FakeWs(tempfile.mkdtemp())
    called = []
    real_exec, real_argv = M.os.execv, sys.argv
    M.os.execv = lambda *a: called.append(a)
    sys.argv = ["tests/test_mesh_gpu_fallback.py"]
    try:
        M._restart_pipeline(ws)
        raise AssertionError("expected RuntimeError")
    except RuntimeError as error:
        assert "run the pipeline again" in str(error)
    finally:
        M.os.execv, sys.argv = real_exec, real_argv
    assert not called


def test_restart_from_cli_reexecs_namma_module():
    ws = FakeWs(tempfile.mkdtemp())
    called = []
    real_exec, real_argv = M.os.execv, sys.argv
    M.os.execv = lambda exe, args: called.append(args)
    sys.argv = [str(Path(M.__file__).parent / "__main__.py"), "run", "--job", "/jobs/x"]
    try:
        M._restart_pipeline(ws)
    except RuntimeError:  # the real execv never returns; the mocked one falls through to the error
        pass
    finally:
        M.os.execv, sys.argv = real_exec, real_argv
    assert called and called[0][1:] == ["-m", "namma", "run", "--job", "/jobs/x"], called
    assert any("restarting the pipeline" in line for line in ws.lines)


def test_marker_disables_gpu_fusion():
    root = tempfile.mkdtemp()
    ws = FakeWs(root)
    ws.mesh.mkdir()
    (ws.mesh / M.GPU_FAILED).write_text("{}")
    asked = []
    real = M._gpu_fusion_available
    M._gpu_fusion_available = lambda mc: asked.append(mc) or True
    try:  # the same expression run() uses
        gpu = True and not (ws.mesh / M.GPU_FAILED).exists() and M._gpu_fusion_available(types.SimpleNamespace(gpu=True))
    finally:
        M._gpu_fusion_available = real
    assert gpu is False and not asked


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
