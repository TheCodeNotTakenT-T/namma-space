"""Two threads writing the same JSON file at once never fail and never leave a half file (status.json race, 10 Dec).

    python tests/test_write_json_threads.py
"""
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namma.workspace import read_json, write_json  # noqa: E402


def main():
    path = Path(tempfile.mkdtemp()) / "status.json"
    errors = []

    def writer(name):
        try:
            for i in range(2000):
                write_json(path, {"writer": name, "i": i})
        except Exception as error:  # the old shared ".tmp" raised FileNotFoundError here
            errors.append(error)

    threads = [threading.Thread(target=writer, args=(n,)) for n in ("heartbeat", "stage")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors[:3]
    assert read_json(path)["i"] == 1999
    assert not list(path.parent.glob("*.tmp")), "temporary files left behind"
    print("write_json threads: OK")


if __name__ == "__main__":
    main()
