"""User-run sign-in and disconnect commands. Neither is an MCP tool."""

import argparse
import sqlite3
import sys
import threading
import webbrowser
from urllib.parse import urlsplit

import uvicorn
from fastapi import HTTPException

from linkedin_mcp import auth_web
from linkedin_mcp.approvals import expire_open_approvals
from linkedin_mcp.config import load_settings
from linkedin_mcp.credential_lock import credential_lock
from linkedin_mcp.credential_store import delete_token
from linkedin_mcp.errors import CredentialStoreError, WorkflowError

CALLBACK_PATH = "/auth/linkedin/callback"


def connect(open_browser: bool) -> int:
    """Serve the callback on loopback until one sign-in succeeds."""
    try:
        redirect = urlsplit(auth_web.get_config()[2])
        port = redirect.port
    except HTTPException as exc:
        print(f"Sign-in cannot start: {exc.detail}", file=sys.stderr)
        return 1
    except ValueError:
        print("Sign-in cannot start: invalid redirect URI port", file=sys.stderr)
        return 1
    if (redirect.scheme != "http" or redirect.hostname not in auth_web.LOOPBACK_HOSTS
            or port is None or redirect.path != CALLBACK_PATH):
        print(
            "Sign-in cannot start: LINKEDIN_REDIRECT_URI must look like "
            f"http://localhost:8000{CALLBACK_PATH}",
            file=sys.stderr,
        )
        return 1

    server = uvicorn.Server(uvicorn.Config(
        auth_web.app, host="127.0.0.1", port=port, access_log=False, log_level="warning",
    ))
    completed = threading.Event()

    def finish() -> None:
        completed.set()
        server.should_exit = True

    auth_web.app.state.on_complete = finish
    address = f"{redirect.scheme}://{redirect.netloc}/connect"
    print(f"Open {address} to sign in. Press Ctrl+C to cancel.", flush=True)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, [address]).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        auth_web.app.state.on_complete = None
    if completed.is_set():
        print("Signed in to LinkedIn.")
        return 0
    print("Sign-in was not completed.", file=sys.stderr)
    return 1


def disconnect(settings_loaded: bool = True) -> int:
    """Remove the stored credential first, then expire open reviews."""
    try:
        with credential_lock():
            return _remove_and_expire(settings_loaded)
    except CredentialStoreError as exc:
        print(f"Disconnect failed: {exc}", file=sys.stderr)
        return 1


def _remove_and_expire(settings_loaded: bool) -> int:
    """Perform the disconnect while no sign-in can change the credential."""
    delete_token()
    print("The stored LinkedIn credential was removed.")
    if not settings_loaded:
        # Without settings the intended database is unknown.
        print(
            "Open reviews were not expired; fix the settings. The next sign-in will expire them.",
            file=sys.stderr,
        )
        return 1
    try:
        expired = expire_open_approvals()
    except (WorkflowError, sqlite3.Error, OSError):
        print(
            "Open reviews could not be expired now; the next sign-in will expire them.",
            file=sys.stderr,
        )
        return 1
    print(f"Open reviews expired: {expired}.")
    print("To revoke access at LinkedIn too, remove the app in your LinkedIn settings.")
    return 0


def main() -> int:
    """Parse the command and run it with shared local settings."""
    parser = argparse.ArgumentParser(description="Connect or disconnect your LinkedIn account")
    parser.add_argument("command", nargs="?", choices=("connect", "disconnect"), default="connect")
    parser.add_argument("--no-browser", action="store_true", help="Print the address only")
    arguments = parser.parse_args()
    disconnecting = arguments.command == "disconnect"
    settings_loaded = True
    try:
        load_settings(include_oauth=not disconnecting)
    except WorkflowError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        if not disconnecting:
            return 1
        settings_loaded = False
    if disconnecting:
        # Removing the credential never depends on readable settings.
        return disconnect(settings_loaded)
    return connect(open_browser=not arguments.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
