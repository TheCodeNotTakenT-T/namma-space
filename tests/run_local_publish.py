"""Local test of namma.publish against a stand-in Cloudflare API (no account, no upload).

    python tests/run_local_publish.py WORK_DIR        # Linux (the uploader uses fcntl)

The stand-in answers the calls publish makes (accounts, KV namespaces, Pages projects) over real HTTP; the upload
itself (wrangler) and the wait for the address are replaced. Checks: a new space gets a project named after it,
a KV namespace and the bindings; a rebuild reuses project, namespace and edit key; a project of the same name that
this job did not make is never touched; token problems give a readable error and a failed record; publish.json
goes to the (folder standing in for) Drive and comes back into a fresh session. Not a test of Cloudflare itself.
"""
import json
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from namma import backup, publish  # noqa: E402
from namma.workspace import Workspace, read_json, write_json  # noqa: E402

TOKEN = "good-token"
STATE = {"projects": {}, "namespaces": [], "calls": []}


class FakeCloudflare(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, result=None, errors=()):
        body = json.dumps({"success": not errors, "errors": [{"message": e} for e in errors], "result": result}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self, method):
        path = self.path.split("?")[0].replace("/client/v4", "")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        STATE["calls"].append((method, path))
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.reply(403, errors=["Authentication error"])
        if path == "/accounts":
            return self.reply(200, [{"id": "acc1", "name": "Team rpk"}])
        if path == "/accounts/acc1/storage/kv/namespaces":
            if method == "POST":
                STATE["namespaces"].append({"id": f"ns{len(STATE['namespaces']) + 1}", "title": body["title"]})
                return self.reply(200, STATE["namespaces"][-1])
            return self.reply(200, STATE["namespaces"])
        if path == "/accounts/acc1/pages/projects":
            if method == "POST":
                project = {**body, "subdomain": f"{body['name']}-x1.pages.dev"}
                STATE["projects"][body["name"]] = project
                return self.reply(200, project)
            return self.reply(200, list(STATE["projects"].values()))
        if path.startswith("/accounts/acc1/pages/projects/"):
            name = path.rsplit("/", 1)[-1]
            project = STATE["projects"].get(name)
            if project is None:
                return self.reply(404, errors=["Project not found"])
            if method == "PATCH":
                project["deployment_configs"] = body["deployment_configs"]
            return self.reply(200, project)
        return self.reply(404, errors=[f"no route {path}"])

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_PATCH(self):
        self.handle_any("PATCH")


def fake_job(root, title="Gyan Mandir Hall"):
    ws = Workspace(root)
    write_json(ws.root / "job.json", {"job_id": "01-hall-abcdef1234", "title": title})
    write_json(ws.stages / "site.json", {"stage": "site"})
    (ws.root / "site").mkdir(exist_ok=True)
    (ws.root / "site" / "index.html").write_text("<!doctype html>")
    return ws


def main(work):
    work = Path(work)
    shutil.rmtree(work, ignore_errors=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCloudflare)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    publish.API = f"http://127.0.0.1:{server.server_port}/client/v4"
    uploads = []
    publish._deploy = lambda ws, token, account, project, title: uploads.append(project)
    publish._answers = lambda url, seconds=300: True
    drive = f"local:{work / 'drive'}"
    remote = "NammaSpaceBackups/01-hall-abcdef1234"
    backup.ensure_folders([remote], drive)

    # token check
    assert publish.check_token(TOKEN) == "Team rpk"
    try:
        publish.check_token("bad")
        raise AssertionError("a bad token must be refused")
    except publish.PublishError as error:
        assert "did not accept the token" in str(error), error
    assert publish.usable_token(f" {TOKEN} ", "NammaSpaceBackups", drive) == TOKEN, "a checked token is used"
    assert publish.usable_token("bad", "NammaSpaceBackups", drive) is None, "a refused token is never used"
    assert publish.usable_token("", "NammaSpaceBackups", drive) is None, "nothing remembered yet"

    # a new space
    ws = fake_job(work / "job")
    first = publish.run(ws.root, TOKEN, remote, drive)
    assert first["state"] == "online" and first["url"] == "https://gyan-mandir-hall-x1.pages.dev", first
    assert first["editor"] == f"{first['url']}/?studio=1#key={first['edit_key']}"
    configs = STATE["projects"]["gyan-mandir-hall"]["deployment_configs"]["production"]
    assert configs["kv_namespaces"]["PLACES"]["namespace_id"] == "ns1"
    assert configs["env_vars"]["NAMMA_JOB"]["value"] == "01-hall-abcdef1234"
    assert len(configs["env_vars"]["EDIT_KEY_SHA256"]["value"]) == 64 and first["edit_key"] not in json.dumps(STATE["projects"])
    assert uploads == ["gyan-mandir-hall"]

    # a rebuild: same project, namespace and edit key
    second = publish.run(ws.root, TOKEN, remote, drive)
    assert (second["project"], second["edit_key"]) == (first["project"], first["edit_key"]) and len(STATE["namespaces"]) == 1
    assert ("PATCH", "/accounts/acc1/pages/projects/gyan-mandir-hall") in STATE["calls"]

    # a project of the same name that this job did not make is left alone
    STATE["projects"]["lecture-hall"] = {"name": "lecture-hall", "subdomain": "lecture-hall.pages.dev",
                                         "deployment_configs": {"production": {"env_vars": {}}}}
    other = fake_job(work / "other", title="Lecture Hall")
    third = publish.run(other.root, TOKEN)
    assert third["project"] == "lecture-hall-abcdef", third["project"]
    assert STATE["projects"]["lecture-hall"]["deployment_configs"] == {"production": {"env_vars": {}}}, "foreign project changed"

    # a refused token: readable error, failed record, nothing new on the account
    try:
        publish.run(other.root, "bad")
        raise AssertionError("a bad token must fail")
    except publish.PublishError:
        pass
    assert publish.status(other.root)["state"] == "failed" and "token" in publish.status(other.root)["error"]

    # Drive: publish.json is backed up and comes back into a fresh session
    fresh = fake_job(work / "fresh")
    restored = backup.restore(fresh.root, remote, drive)
    assert "publish.json" in restored["restored"], restored
    assert read_json(fresh.root / "publish.json")["edit_key"] == first["edit_key"]

    # the remembered token
    publish.remember_token(TOKEN, "NammaSpaceBackups", drive)
    publish.remember_token(TOKEN + "2", "NammaSpaceBackups", drive)
    publish._remembered.clear()
    assert publish.saved_token("NammaSpaceBackups", drive) == TOKEN + "2"
    server.shutdown()
    print("ALL PUBLISH CHECKS PASSED")


if __name__ == "__main__":
    main(sys.argv[1])
