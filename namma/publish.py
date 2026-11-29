"""Put a finished space online: a Cloudflare Pages site of its own (free plan), with places saved live.

    CLOUDFLARE_API_TOKEN=... python -m namma.publish --job DIR [--remote NammaSpaceBackups/<job>] [--fs drive]

1. finds the token's Cloudflare account,
2. makes the space's Workers KV namespace (its live places) and its Pages project, named after the space;
   a name that already belongs to anything else gets the job's hash added, so nothing is ever overwritten,
3. binds both to the project, with the SHA-256 of the space's edit key,
4. uploads <job>/site with wrangler (viewer/node_modules; Node.js from the GPU venv), which also deploys
   viewer/functions/: the function that serves the live places and saves them,
5. waits until the address answers.
<job>/publish.json holds the state, the address and the editor link (<url>/?studio=1#key=<edit key>; whoever has
it can change the places). It is backed up to Drive (stage "published"), so later sessions keep the same links.
The token needs three Account permissions: Cloudflare Pages Edit, Workers KV Storage Edit, Account Settings Read.
Standard library only: it runs with the notebook's Python, in namma.driver after a build or from the studio.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from namma import backup
from namma.workspace import Workspace, read_json, write_json

REPO = Path(__file__).resolve().parents[1]
VIEWER = REPO / "viewer"
NODE_BIN = REPO / ".venv" / "bin"  # Node.js from nodejs-wheel in the GPU venv
WRANGLER = VIEWER / "node_modules" / "wrangler" / "bin" / "wrangler.js"
API = "https://api.cloudflare.com/client/v4"
AGENT = {"User-Agent": "namma-space-studio"}
TOKEN_FILE = "_settings/cloudflare-token"  # in the Drive backups folder, only when the user asks to remember it


class PublishError(RuntimeError):
    pass


# ---- the Cloudflare token, remembered on Drive when asked -------------------------------------------
_remembered = {}


def saved_token(remote_root, fs_spec="drive"):
    """The token an earlier session remembered on Drive: read once per session; None while Drive is not connected."""
    if remote_root not in _remembered:
        try:
            fs, prefix = backup.drive_fs(fs_spec)
            path = f"{prefix}{remote_root}/{TOKEN_FILE}"
            text = fs.cat_file(path).decode().strip() if fs.exists(path) else ""
            _remembered[remote_root] = text or None
        except Exception:
            return None
    return _remembered[remote_root]


def remember_token(token, remote_root, fs_spec="drive"):
    fs, prefix = backup.drive_fs(fs_spec)
    path = f"{prefix}{remote_root}/{TOKEN_FILE}"
    fs.makedirs(path.rsplit("/", 1)[0], exist_ok=True)
    if fs.exists(path):  # Drive keeps two files of the same name side by side; replace, never add
        fs.rm(path)
    with fs.open(path, "wb") as f:
        f.write(token.encode())
    _remembered[remote_root] = token


# ---- Cloudflare ------------------------------------------------------------------------------------
def _messages(data):
    errors = (data or {}).get("errors", [])
    return "; ".join(": ".join([e.get("message", "")] + [c.get("message", "") for c in e.get("error_chain", [])])
                     for e in errors) or "no details"


def _api(token, method, path, body=None):
    """One Cloudflare API call. A GET for something that does not exist returns None."""
    request = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={**AGENT, "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404 and method == "GET":
            return None
        try:
            data = json.load(error)
        except ValueError:
            data = {}
        if error.code in (401, 403) or any(e.get("code") == 6003 for e in data.get("errors", [])):  # 6003: malformed token
            raise PublishError(f"Cloudflare did not accept the token ({_messages(data)}). Make one with the three "
                               "permissions the studio lists.") from None
        raise PublishError(f"Cloudflare refused {method} {path.split('?')[0]}: {_messages(data)}") from None
    if not data.get("success"):
        raise PublishError(f"Cloudflare refused {method} {path.split('?')[0]}: {_messages(data)}")
    return data.get("result")


def _account(token):
    accounts = _api(token, "GET", "/accounts?per_page=50") or []
    if not accounts:
        raise PublishError("The token reaches no Cloudflare account: give it Account Settings Read on your account.")
    return accounts[0]


_checked = {}  # token -> passed check_token in this session


def check_token(token):
    """Fail when the token is pasted, not after a build: it must reach an account, its Pages and its KV storage.
    Read-only calls. Returns the account's name."""
    _checked[token] = False
    account = _account(token)
    for what, path in (("Cloudflare Pages", "pages/projects"), ("Workers KV Storage", "storage/kv/namespaces")):
        try:
            _api(token, "GET", f"/accounts/{account['id']}/{path}")
        except PublishError:
            raise PublishError(f"The token cannot use {what}: give it the permission Account · {what} · Edit.") from None
    _checked[token] = True
    return account.get("name") or account["id"]


def usable_token(typed, remote_root, fs_spec="drive"):
    """The token to publish with: one typed in the studio once check_token passed it, else the one remembered on Drive."""
    typed = (typed or "").strip()
    if typed:
        return typed if _checked.get(typed) else None
    return saved_token(remote_root, fs_spec)


def _namespace(token, account, title):
    """The KV namespace holding the space's live places (found by title, else created)."""
    for page in range(1, 100):
        listed = _api(token, "GET", f"/accounts/{account}/storage/kv/namespaces?per_page=100&page={page}") or []
        for namespace in listed:
            if namespace["title"] == title:
                return namespace["id"]
        if len(listed) < 100:
            break
    return _api(token, "POST", f"/accounts/{account}/storage/kv/namespaces", {"title": title})["id"]


def _configs(namespace, key, job_id):
    """The project's bindings: live places (KV), the edit key's SHA-256, and which job owns the project."""
    one = {"kv_namespaces": {"PLACES": {"namespace_id": namespace}},
           "env_vars": {"EDIT_KEY_SHA256": {"type": "plain_text", "value": hashlib.sha256(key.encode()).hexdigest()},
                        "NAMMA_JOB": {"type": "plain_text", "value": job_id}}}
    return {"production": one, "preview": one}


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40].strip("-") or "space"


def _project(token, account, earlier, title, job_id, configs):
    """The space's own Pages project, created or brought up to date. A project this job did not make (another
    space, or one made by hand) is never touched: the name gets the job's hash instead."""
    base = _slug(title)
    names = ([earlier] if earlier else []) + [base, f"{base[:33].strip('-')}-{job_id.rsplit('-', 1)[-1][:6]}"]
    for name in dict.fromkeys(names):
        path = f"/accounts/{account}/pages/projects/{name}"
        project = _api(token, "GET", path)
        if project is None:
            return _api(token, "POST", f"/accounts/{account}/pages/projects",
                        {"name": name, "production_branch": "main", "deployment_configs": configs})
        owner = ((project.get("deployment_configs") or {}).get("production") or {}).get("env_vars") or {}
        if (owner.get("NAMMA_JOB") or {}).get("value") == job_id:
            return _api(token, "PATCH", path, {"deployment_configs": configs})
    raise PublishError(f"The Cloudflare projects {', '.join(names)} belong to something else; rename the space and try again.")


def _deploy(ws, token, account, project, title):
    """Upload the site (only files Cloudflare does not have yet) and the live-places function."""
    if not WRANGLER.exists():
        raise PublishError("wrangler is missing from viewer/node_modules: run molab_setup.sh (step 'viewer')")
    env = {**os.environ, "PATH": os.pathsep.join((str(NODE_BIN), os.environ.get("PATH", ""))), "CLOUDFLARE_API_TOKEN": token,
           "CLOUDFLARE_ACCOUNT_ID": account, "WRANGLER_SEND_METRICS": "false", "CI": "1"}
    cmd = ["node", str(WRANGLER), "pages", "deploy", str(ws.root / "site"), "--project-name", project, "--branch", "main",
           "--commit-message", title[:200], "--commit-dirty=true"]
    result = subprocess.run(cmd, cwd=VIEWER, env=env, capture_output=True, text=True, timeout=3600)  # cwd: viewer/functions
    with open(ws.logs / "publish.log", "a") as log:
        log.write(f"$ wrangler pages deploy site --project-name {project}\n{result.stdout}{result.stderr}\n")
    if result.returncode:
        lines = [line for line in (result.stderr + result.stdout).splitlines() if line.strip()]
        raise PublishError("The upload to Cloudflare failed: " + (" ".join(lines[-3:]) if lines else f"exit {result.returncode}"))


def _answers(url, seconds=300):
    """Wait until the new address serves the space and its places (a new project takes a minute or two)."""
    deadline = time.time() + seconds
    while True:
        try:
            for path in ("/scene/scene.json", "/scene/venue.json"):
                with urllib.request.urlopen(urllib.request.Request(url + path, headers=AGENT), timeout=30) as response:
                    json.load(response)
            return True
        except (OSError, ValueError):
            if time.time() > deadline:
                return False
            time.sleep(10)


def live_places(url):
    """The places saved on the live site so far (venue.json text)."""
    with urllib.request.urlopen(urllib.request.Request(url + "/scene/venue.json", headers=AGENT), timeout=30) as response:
        return response.read().decode("utf-8")


# ---- the job's publish record ------------------------------------------------------------------------
def _note(ws, **fields):
    record = read_json(ws.root / "publish.json", {})
    record.update(fields, updated=time.time())
    write_json(ws.root / "publish.json", record)
    return record


def status(job_dir):
    """The job's publish record; a publish whose process is gone reads as stopped."""
    record = read_json(Path(job_dir) / "publish.json", {})
    if record.get("state") == "publishing" and not Path(f"/proc/{record.get('pid')}").exists():
        record = {**record, "state": "failed", "error": "The upload stopped (molab restarted?). Put it online again."}
    return record


def _save_to_drive(ws, remote, fs_spec):
    """Back up publish.json (address and edit key). The job's own uploader may still hold the lock: wait for it."""
    entry = backup.commit(ws, "published", files=[ws.root / "publish.json"])
    deadline = time.time() + 900
    while not (entry / "UPLOADED.json").exists() and time.time() < deadline:
        backup.upload_loop(ws.root, remote, fs_spec, once=True)
        if not (entry / "UPLOADED.json").exists():
            time.sleep(15)


def run(job_dir, token, remote=None, fs_spec="drive"):
    ws = Workspace(job_dir)
    if not (ws.stages / "site.json").exists():
        raise PublishError("Build the space first: there is no website yet.")
    job_id = ws.job["job_id"]
    title = ws.job.get("title") or job_id
    record = _note(ws, state="publishing", step="Finding your Cloudflare account", error=None, pid=os.getpid())
    key = record.get("edit_key") or secrets.token_urlsafe(24)
    try:
        _note(ws, edit_key=key)
        account = _account(token)["id"]
        _note(ws, step="Preparing the store for live places")
        namespace = _namespace(token, account, f"namma-space-places-{job_id}")
        project = _project(token, account, record.get("project"), title, job_id, _configs(namespace, key, job_id))
        url = f"https://{project['subdomain']}"
        _note(ws, step=f"Uploading the website to {url}", project=project["name"], url=url, editor=f"{url}/?studio=1#key={key}")
        _deploy(ws, token, account, project["name"], title)
        _note(ws, step="Waiting for the new address to answer")
        record = _note(ws, state="online", step=None, published=time.time(), reachable=_answers(url))
    except Exception as error:
        _note(ws, state="failed", step=None, error=str(error))
        raise
    if remote:
        _save_to_drive(ws, remote, fs_spec)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m namma.publish")
    parser.add_argument("--job", required=True)
    parser.add_argument("--remote", help="the job's Drive backup folder, e.g. NammaSpaceBackups/<job id>")
    parser.add_argument("--fs", default="drive")
    args = parser.parse_args(argv)
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", "").strip()
    if not token:
        print("Set CLOUDFLARE_API_TOKEN", file=sys.stderr)
        return 2
    try:
        print(json.dumps({k: v for k, v in run(args.job, token, args.remote, args.fs).items() if k not in ("edit_key", "editor")}))
        return 0
    except PublishError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
