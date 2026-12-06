"""Google Drive sign-in from inside the studio, for molab's app view (it has no Files panel, where molab's Remote
storage cell signs in).

It is the same sign-in that cell runs: gdrive_fsspec asks pydata-google-auth for full Drive access
(`GoogleDriveFileSystem(auth_kwargs={"use_local_webserver": False})`), which uses pydata-google-auth's web-app
OAuth client; Google's page then shows a code to paste back. The login is saved where gdrive_fsspec
(token="cache"), namma.backup and namma.session read it, so the rest of the studio cannot tell the two apart. The
client, addresses and options are read from pydata-google-auth itself, so this follows the library.

start() and finish() must run in the same Python process: the pending flow holds the PKCE verifier Google checks
when the code is exchanged. Notebook Python only (pydata-google-auth and google-auth-oauthlib come with gdrive_fsspec).
"""
SCOPES = ["https://www.googleapis.com/auth/drive"]  # gdrive_fsspec's default access, "full_control"
_pending = None


def start():
    """The Google sign-in address to open in a new tab; a later finish() completes it."""
    global _pending
    import importlib
    importlib.invalidate_caches()  # gdrive_fsspec and its login libraries may have been installed a moment ago
    from google_auth_oauthlib import flow
    from pydata_google_auth import auth
    config = {"installed": {"client_id": auth.WEBAPP_CLIENT_ID, "client_secret": auth.WEBAPP_CLIENT_SECRET,
                            "redirect_uris": [auth.WEBAPP_REDIRECT_URI, "urn:ietf:wg:oauth:2.0:oob"],
                            "auth_uri": auth.GOOGLE_AUTH_URI, "token_uri": auth.GOOGLE_TOKEN_URI}}
    pending = flow.InstalledAppFlow.from_client_config(config, scopes=SCOPES)
    pending.redirect_uri = auth.WEBAPP_REDIRECT_URI  # as pydata_google_auth.auth._run_webapp sets it
    url, _ = pending.authorization_url(**getattr(auth, "AUTH_URI_KWARGS", {}))
    _pending = pending
    return url


def finish(code):
    """Exchange the code Google showed for a login and save it. Returns None, or what went wrong in plain words."""
    global _pending
    code = (code or "").strip()
    if _pending is None:
        return "Press Connect Google Drive first, then use the link it gives."
    if not code:
        return "Paste the code Google showed you after you allowed access."
    try:
        _pending.fetch_token(code=code)
    except Exception as error:  # a mistyped, reused or expired code
        return (f"Google did not accept that code ({type(error).__name__}). Press Connect Google Drive again and use "
                "the new link; each code works once, for a few minutes.")
    from pydata_google_auth import cache
    cache.READ_WRITE.save(_pending.credentials)
    _pending = None
    return None
