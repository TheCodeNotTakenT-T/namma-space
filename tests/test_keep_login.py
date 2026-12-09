"""The Google login is kept next to the notebook and comes back in a fresh session (no Google, no molab):

    python tests/test_keep_login.py
"""
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from namma import session  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp())
    live, notebook = root / "home" / ".config" / "pydata" / "creds.json", root / "marimo"
    kept = notebook / ".namma-drive-login.json"

    assert not session.keep_login(live, kept), "no login anywhere: not connected"
    notebook.mkdir()
    live.parent.mkdir(parents=True)
    live.write_text('{"refresh_token": "first"}')
    assert session.keep_login(live, kept) and kept.read_text() == live.read_text(), "a new login is kept"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600 or sys.platform == "win32", "kept only for this user"

    inode = kept.stat().st_ino
    live.write_text('{"refresh_token": "second"}')
    session.keep_login(live, kept)
    assert "second" in kept.read_text(), "a newer login replaces the kept one"
    assert kept.stat().st_ino == inode or sys.platform == "win32", "rewritten in place: molab keeps tracking the file"

    placeholder_live, placeholder = root / "fresh" / "creds.json", notebook / "made-in-files-panel.json"
    placeholder.write_text("")
    assert not session.keep_login(placeholder_live, placeholder), "an empty placeholder is not a login"
    assert not placeholder_live.exists()

    live.unlink()  # a molab reset: the cache is gone, the notebook folder stays
    assert session.keep_login(live, kept) and "second" in live.read_text(), "a fresh session gets the login back"

    laptop = root / "laptop" / "creds.json"
    laptop.parent.mkdir()
    laptop.write_text("{}")
    away = root / "no-notebook-folder" / ".namma-drive-login.json"
    assert session.keep_login(laptop, away) and not away.exists(), "no notebook folder: nothing is written"
    print("keep login: OK")


if __name__ == "__main__":
    main()
