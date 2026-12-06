"""The studio's own Google Drive sign-in (namma.drive_login), without Google: the sign-in address must be the one
molab's Remote storage cell would show (pydata-google-auth's web-app client and page, full Drive access, PKCE), a
bad or missing code must give a plain message, and a login must land where gdrive_fsspec, namma.backup and
namma.session look for it.

    python tests/test_drive_login.py        # needs gdrive_fsspec (pydata-google-auth, google-auth-oauthlib)

The code exchange itself is Google's; a stand-in flow returns credentials here.
"""
import json
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="namma-drive-login-")
os.environ["HOME"] = HOME  # pydata-google-auth fixes its credentials path at import: keep the real login untouched
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import pydata_google_auth.auth as auth  # noqa: E402
import pydata_google_auth.cache as cache  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402

from namma import drive_login, session  # noqa: E402


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        sys.exit(1)


class Granted:
    """A flow whose code exchange succeeded."""
    def __init__(self):
        self.credentials = Credentials(token="access", refresh_token="refresh-1", client_id=auth.WEBAPP_CLIENT_ID,
                                       client_secret=auth.WEBAPP_CLIENT_SECRET, token_uri=auth.GOOGLE_TOKEN_URI,
                                       scopes=drive_login.SCOPES)
        self.codes = []

    def fetch_token(self, code):
        self.codes.append(code)


class Refused:
    def fetch_token(self, code):
        raise ValueError("(invalid_grant) Bad Request")


def main():
    check(cache.READ_WRITE._path.startswith(HOME), "the test writes its login under a scratch home")
    check(drive_login.finish("x") is not None, "finish before start asks to press Connect first")
    url = drive_login.start()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    check(url.startswith(auth.GOOGLE_AUTH_URI), "the address is Google's sign-in page")
    check(query.get("client_id") == [auth.WEBAPP_CLIENT_ID], "pydata-google-auth's web-app client, as molab's cell uses")
    check(query.get("redirect_uri") == [auth.WEBAPP_REDIRECT_URI], "Google shows the code on pydata-google-auth's page")
    check(query.get("scope") == ["https://www.googleapis.com/auth/drive"], "full Drive access, gdrive_fsspec's default")
    check(query.get("code_challenge_method") == ["S256"] and query.get("code_challenge"), "PKCE challenge included")
    for key, value in getattr(auth, "AUTH_URI_KWARGS", {}).items():
        check(query.get(key) == [str(value)], f"the library's own sign-in option {key}={value}")
    check(drive_login.finish("   ") is not None and drive_login._pending is not None, "an empty code is refused; the sign-in stays open")

    drive_login._pending = Refused()
    message = drive_login.finish("4/0Abad")
    check(message is not None and "did not accept" in message, f"a refused code says so: {message}")
    check(not os.path.exists(cache.READ_WRITE._path) and not session.drive_connected(), "nothing saved for a refused code")

    granted = drive_login._pending = Granted()
    check(drive_login.finish("  4/0Agood \n") is None and granted.codes == ["4/0Agood"], "a good code (trimmed) is exchanged")
    check(drive_login._pending is None, "the finished sign-in is forgotten")
    check(session.drive_connected(), "the studio now sees Google Drive connected (namma.session)")
    # pydata-google-auth's loader refreshes the saved login with Google before handing it out (no access token is
    # stored), which a stand-in token cannot pass; so check the file it reads, field by field.
    with open(cache.READ_WRITE._path) as saved_file:
        saved = json.load(saved_file)
    check(saved.get("type") == "authorized_user" and saved.get("refresh_token") == "refresh-1"
          and saved.get("client_id") == auth.WEBAPP_CLIENT_ID and saved.get("client_secret") == auth.WEBAPP_CLIENT_SECRET
          and saved.get("token_uri") == auth.GOOGLE_TOKEN_URI and saved.get("scopes") == drive_login.SCOPES,
          "the login is in pydata-google-auth's cache file, as gdrive_fsspec (token='cache') reads it")
    print("ALL DRIVE LOGIN CHECKS PASSED")


if __name__ == "__main__":
    main()
