"""Local LinkedIn OAuth 2.0 authorization-code callback application.

Run it with `linkedin-mcp-auth`, which binds to loopback and disables the
access log so authorization codes are not written anywhere.
"""

import os
import secrets
import re
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import SplitResult, urlencode, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from linkedin_mcp.approvals import expire_open_approvals
from linkedin_mcp.config import load_settings
from linkedin_mcp.credential_lock import credential_lock
from linkedin_mcp.credential_store import (
    CredentialStoreError,
    delete_token_if_current,
    save_token,
    stored_subject,
)
from linkedin_mcp.errors import WorkflowError
from linkedin_mcp.oidc import verify_id_token

app = FastAPI(
    title="LinkedIn MCP Local OAuth",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1"})
FLOW_COOKIE = "linkedin_mcp_flow"
FLOW_SECONDS = 600

# Only one pending authorization is supported in this local application.
pending_state: str | None = None
pending_browser: str | None = None
pending_expiry: float = 0.0
# Request handlers run on several threads; the three values change together.
flow_lock = threading.Lock()


def _valid_redirect(redirect: SplitResult) -> bool:
    """Allow HTTPS, or plain HTTP on this machine only, without user information."""
    if not redirect.hostname or "@" in redirect.netloc:
        return False
    if redirect.port == 0 or redirect.fragment:
        return False
    if redirect.scheme == "https":
        return True
    return redirect.scheme == "http" and redirect.hostname in LOOPBACK_HOSTS


def get_config() -> tuple[str, str, str, str]:
    """Return required OAuth settings or fail closed."""
    try:
        load_settings(include_oauth=True)
    except WorkflowError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None

    client_id = os.getenv("LINKEDIN_CLIENT_ID", "").strip()
    client_secret = os.getenv("LINKEDIN_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("LINKEDIN_REDIRECT_URI", "").strip()
    scopes = os.getenv("LINKEDIN_SCOPES", "").strip() or "openid profile email"

    if not all((client_id, client_secret, redirect_uri)):
        raise HTTPException(
            status_code=500,
            detail="LinkedIn OAuth configuration is incomplete",
        )

    try:
        accepted = "#" not in redirect_uri and _valid_redirect(urlsplit(redirect_uri))
    except ValueError:
        accepted = False
    if not accepted:
        raise HTTPException(
            status_code=500,
            detail="Invalid configured OAuth redirect URI",
        )

    if "openid" not in re.split(r"[,\s]+", scopes):
        raise HTTPException(status_code=500, detail="LINKEDIN_SCOPES must include openid")

    return client_id, client_secret, redirect_uri, scopes


def _require_expected_host(request: Request, redirect_uri: str) -> None:
    """Reject requests addressed to another host name, such as DNS rebinding."""
    if request.url.hostname not in LOOPBACK_HOSTS | {urlsplit(redirect_uri).hostname}:
        raise HTTPException(status_code=400, detail="Unexpected host")


def http_client() -> httpx.Client:
    """Create the outbound client; tests replace this boundary."""
    return httpx.Client(timeout=20.0)


@app.get("/connect")
def connect(request: Request) -> RedirectResponse:
    """Start the authorization-code flow for this browser."""
    global pending_state, pending_browser, pending_expiry

    client_id, _, redirect_uri, scopes = get_config()
    _require_expected_host(request, redirect_uri)

    redirect = urlsplit(redirect_uri)
    # The cookie must be set on the same host name that receives the callback.
    if request.url.hostname != redirect.hostname:
        return RedirectResponse(f"{redirect.scheme}://{redirect.netloc}/connect", status_code=302)

    state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with flow_lock:
        pending_state, pending_browser = state, browser
        pending_expiry = time.monotonic() + FLOW_SECONDS

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": scopes,
    }

    response = RedirectResponse(f"{AUTHORIZE_URL}?{urlencode(params)}", status_code=302)
    response.set_cookie(
        FLOW_COOKIE, browser, max_age=FLOW_SECONDS, httponly=True,
        samesite="lax", secure=redirect.scheme == "https",
    )
    return response


def _matches(received: str | None, expected: str | None) -> bool:
    """Compare in constant time, including non-ASCII input."""
    if received is None or expected is None:
        return False
    return secrets.compare_digest(
        received.encode("utf-8", "surrogatepass"), expected.encode("utf-8")
    )


def _complete_sign_in(code: str, client_id: str, client_secret: str, redirect_uri: str) -> None:
    """Exchange the code, establish who signed in and store the credential."""
    with http_client() as client:
        response = client.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        response.raise_for_status()
        token_response = response.json()
        if not isinstance(token_response, dict):
            raise ValueError("Unexpected token response")
        subject = verify_id_token(token_response.get("id_token"), client_id, client)

    # Other sign-in and disconnect processes wait until this account change is complete.
    with credential_lock():
        _replace_credential(token_response, subject)


def _replace_credential(token_response: dict[str, Any], subject: str) -> None:
    """Expire stale reviews around saving the new credential."""
    # Reviews made under another or unknown account must not survive. This runs
    # first so a failure leaves the previous credential in place.
    changed = stored_subject() != subject
    if changed:
        expire_open_approvals()
    save_token(token_response, subject)
    if changed:
        # Catch a review requested between the first sweep and the new credential.
        try:
            expire_open_approvals()
        except Exception:
            delete_token_if_current(token_response["access_token"])
            raise


@app.get("/auth/linkedin/callback")
def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> PlainTextResponse:
    """Validate state and browser, then exchange the one-time code."""
    global pending_state, pending_browser, pending_expiry

    with flow_lock:
        valid = (
            _matches(state, pending_state)
            and _matches(request.cookies.get(FLOW_COOKIE), pending_browser)
            and time.monotonic() < pending_expiry
        )
        # Consume before any network request; a mismatch leaves the real one pending.
        if valid:
            pending_state = pending_browser = None
            pending_expiry = 0.0

    if not valid:
        raise HTTPException(status_code=403, detail="Invalid or expired OAuth state")

    if error:
        raise HTTPException(status_code=400, detail="LinkedIn authorization was not completed")

    if not code:
        raise HTTPException(status_code=400, detail="LinkedIn authorization code is missing")

    client_id, client_secret, redirect_uri, _ = get_config()
    _require_expected_host(request, redirect_uri)

    try:
        _complete_sign_in(code, client_id, client_secret, redirect_uri)
    except WorkflowError as exc:
        raise HTTPException(status_code=409, detail=f"{exc.code}: {exc}") from None
    except (httpx.HTTPError, ValueError, CredentialStoreError, sqlite3.Error, OSError):
        raise HTTPException(
            status_code=502,
            detail="LinkedIn sign-in could not be verified or stored",
        ) from None

    page = PlainTextResponse(
        "LinkedIn sign-in successful. Close this window and return to your assistant."
    )
    page.delete_cookie(FLOW_COOKIE)
    on_complete = getattr(app.state, "on_complete", None)
    if on_complete is not None:
        on_complete()
    return page
