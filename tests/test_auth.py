"""Offline sign-in tests: fake keyring, fake LinkedIn and locally signed tokens."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from linkedin_mcp import approvals, auth_cli, auth_web, credential_store, drafts, oidc
from linkedin_mcp.errors import WorkflowError

CLIENT_ID = "fake-client-id"
REDIRECT = "http://localhost:8000/auth/linkedin/callback"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())) | {"kid": "test-key"}


def id_token(key=KEY, kid="test-key", algorithm="RS256", **changes):
    now = int(time.time())
    claims = {"iss": "https://www.linkedin.com/oauth", "aud": CLIENT_ID, "sub": "member-a",
              "iat": now, "exp": now + 600} | changes
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})


class FakeLinkedIn:
    """Answer the token and key endpoints without any network."""

    def __init__(self):
        self.token = {"access_token": "fake-access-token", "expires_in": 3600,
                      "scope": "openid,profile", "id_token": id_token()}
        self.requests: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        if str(request.url) == auth_web.TOKEN_URL:
            return httpx.Response(200, json=self.token)
        if str(request.url) == oidc.JWKS_URL:
            return httpx.Response(200, json={"keys": [PUBLIC_JWK]})
        pytest.fail(f"Unexpected request to {request.url}")

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))


@pytest.fixture
def store(monkeypatch):
    """Replace the OS credential store with a dictionary."""
    saved: dict[tuple[str, str], str] = {}
    keyring = credential_store.keyring
    monkeypatch.setattr(keyring, "get_password", lambda s, a: saved.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: saved.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: saved.pop((s, a)))
    return saved


@pytest.fixture
def linkedin(monkeypatch, store):
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "fake-test-secret")
    monkeypatch.setenv("LINKEDIN_REDIRECT_URI", REDIRECT)
    monkeypatch.setattr(auth_web, "pending_state", None)
    monkeypatch.setattr(auth_web, "pending_browser", None)
    fake = FakeLinkedIn()
    monkeypatch.setattr(auth_web, "http_client", fake.client)
    return fake


def browser() -> TestClient:
    return TestClient(auth_web.app, base_url="http://localhost:8000", follow_redirects=False)


def start(client: TestClient) -> str:
    response = client.get("/connect")
    assert response.status_code == 302
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


def finish(client: TestClient, state: str, **params):
    query = {"state": state, "code": "fake-code"} | params
    return client.get("/auth/linkedin/callback", params=query)


def approved_review() -> str:
    approval = approvals.create_approval(drafts.create_draft("Bound review")["id"])
    approvals.decide_approval(approval["id"], True)
    return approval["id"]


def saved_record(store) -> dict:
    return json.loads(next(iter(store.values())))


def test_sign_in_stores_verified_subject_and_nothing_extra(linkedin, store):
    client = browser()
    completed = []
    auth_web.app.state.on_complete = lambda: completed.append(True)
    try:
        response = finish(client, start(client))
    finally:
        auth_web.app.state.on_complete = None

    assert response.status_code == 200 and completed == [True]
    record = saved_record(store)
    assert record["subject"] == "member-a"
    assert set(record) == {"access_token", "expires_at", "scope", "subject"}
    assert "fake-access-token" not in response.text


def test_flow_cookie_is_restricted(linkedin):
    cookie = browser().get("/connect").headers["set-cookie"].lower()

    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=600" in cookie


@pytest.mark.parametrize("wrong", ["wrong", "ünïcode", ""])
def test_wrong_state_does_not_cancel_the_real_sign_in(linkedin, wrong):
    client = browser()
    state = start(client)

    assert finish(client, wrong).status_code == 403
    assert finish(client, state).status_code == 200


def test_other_browser_cannot_complete_the_flow(linkedin, store):
    owner = browser()
    state = start(owner)

    assert finish(browser(), state).status_code == 403
    assert not store and not linkedin.requests
    assert finish(owner, state).status_code == 200


def test_state_is_single_use_and_expires(linkedin, monkeypatch):
    client = browser()
    state = start(client)
    assert finish(client, state).status_code == 200
    assert finish(client, state).status_code == 403

    state = start(client)
    monkeypatch.setattr(auth_web, "pending_expiry", time.monotonic() - 1)
    assert finish(client, state).status_code == 403


def test_other_host_names_are_refused_or_redirected(linkedin):
    rebound = TestClient(auth_web.app, base_url="http://evil.example:8000", follow_redirects=False)
    assert rebound.get("/connect").status_code == 400

    numeric = TestClient(auth_web.app, base_url="http://127.0.0.1:8000", follow_redirects=False)
    response = numeric.get("/connect")
    assert response.headers["location"] == "http://localhost:8000/connect"
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("uri", [
    "http://localhost:80@evil.example/callback", "http://evil.example/callback",
    "ftp://localhost/callback", "http://[broken/callback",
])
def test_unsafe_redirect_uri_is_rejected(linkedin, monkeypatch, uri):
    monkeypatch.setenv("LINKEDIN_REDIRECT_URI", uri)

    assert browser().get("/connect").status_code == 500


@pytest.mark.parametrize("bad", [
    {"id_token": None},
    {"id_token": "not-a-token"},
    {"id_token": id_token(key=OTHER_KEY)},
    {"id_token": id_token(kid="unknown")},
    {"id_token": id_token(aud="someone-else")},
    {"id_token": id_token(iss="https://evil.example")},
    {"id_token": id_token(exp=int(time.time()) - 600)},
    {"id_token": id_token(exp=None)},
    {"id_token": id_token(sub="")},
    {"id_token": id_token(key="shared-secret-that-is-long-enough-123", algorithm="HS256")},
    {"expires_in": None},
    {"expires_in": 0},
    {"expires_in": "soon"},
    {"access_token": ""},
])
def test_unverifiable_responses_save_nothing(linkedin, store, bad):
    linkedin.token = {k: v for k, v in (linkedin.token | bad).items() if v is not None}
    client = browser()

    response = finish(client, start(client))

    assert response.status_code == 502
    assert not store


def test_documented_issuer_is_also_accepted(linkedin):
    linkedin.token["id_token"] = id_token(iss="https://www.linkedin.com")
    client = browser()

    assert finish(client, start(client)).status_code == 200


def test_denied_authorization_saves_nothing(linkedin, store):
    client = browser()

    assert finish(client, start(client), error="user_cancelled").status_code == 400
    assert not store and not linkedin.requests


@pytest.mark.parametrize("subject,status", [("member-a", "APPROVED"), ("member-b", "EXPIRED")])
def test_account_change_expires_reviews(linkedin, store, subject, status):
    credential_store.save_token({"access_token": "old", "expires_in": 60}, "member-a")
    approval_id = approved_review()
    linkedin.token["id_token"] = id_token(sub=subject)
    client = browser()

    assert finish(client, start(client)).status_code == 200

    assert approvals.get_approval(approval_id)["status"] == status


def test_unknown_previous_account_expires_reviews(linkedin):
    approval_id = approved_review()
    client = browser()

    finish(client, start(client))

    assert approvals.get_approval(approval_id)["status"] == "EXPIRED"


def test_failure_to_expire_keeps_the_old_credential(linkedin, store, monkeypatch):
    credential_store.save_token({"access_token": "old", "expires_in": 60}, "member-old")

    def refuse():
        raise WorkflowError("STORAGE_NOT_READY", "Choose a database first")

    monkeypatch.setattr(auth_web, "expire_open_approvals", refuse)
    client = browser()

    response = finish(client, start(client))

    assert response.status_code == 409 and "STORAGE_NOT_READY" in response.text
    assert saved_record(store)["subject"] == "member-old"


def test_expiry_covers_all_namespaces(monkeypatch):
    first = approved_review()
    monkeypatch.setenv("LINKEDIN_LOCAL_ACCOUNT_ID", "second")
    second = approved_review()

    assert approvals.expire_open_approvals() == 2
    assert approvals.get_approval(second)["status"] == "EXPIRED"
    monkeypatch.delenv("LINKEDIN_LOCAL_ACCOUNT_ID")
    assert approvals.get_approval(first)["status"] == "EXPIRED"


def test_disconnect_removes_credential_and_expires_reviews(store, capsys):
    credential_store.save_token({"access_token": "old", "expires_in": 60}, "member-a")
    approval_id = approved_review()

    assert auth_cli.disconnect() == 0
    assert not store
    assert approvals.get_approval(approval_id)["status"] == "EXPIRED"
    assert "old" not in capsys.readouterr().out.split()
    assert auth_cli.disconnect() == 0  # nothing left to remove


def test_stored_subject_survives_expiry_and_tolerates_old_records(store):
    store[(credential_store.SERVICE, credential_store.ACCOUNT)] = json.dumps(
        {"access_token": "t", "expires_at": 0, "scope": "", "subject": "member-a"})
    assert credential_store.load_token() is None
    assert credential_store.stored_subject() == "member-a"

    store[(credential_store.SERVICE, credential_store.ACCOUNT)] = json.dumps(
        {"access_token": "t", "expires_at": 0})
    assert credential_store.stored_subject() is None


def test_connect_command_binds_loopback_without_access_log(linkedin, monkeypatch):
    seen = {}

    class FakeServer:
        def __init__(self, config):
            seen.update(host=config.host, port=config.port, access_log=config.access_log)
            self.should_exit = False

        def run(self):
            client = browser()
            finish(client, start(client))
            seen["stopped"] = self.should_exit

    monkeypatch.setattr(auth_cli.uvicorn, "Server", FakeServer)

    assert auth_cli.connect(open_browser=False) == 0
    assert seen == {"host": "127.0.0.1", "port": 8000, "access_log": False, "stopped": True}
    assert auth_web.app.state.on_complete is None


@pytest.mark.parametrize("uri", [
    "https://example.com/auth/linkedin/callback", "http://localhost/auth/linkedin/callback",
    "http://localhost:8000/other", "http://localhost:99999/auth/linkedin/callback",
])
def test_connect_command_requires_a_loopback_redirect(linkedin, monkeypatch, uri):
    monkeypatch.setenv("LINKEDIN_REDIRECT_URI", uri)
    monkeypatch.setattr(auth_cli.uvicorn, "Server", lambda config: pytest.fail("must not start"))

    assert auth_cli.connect(open_browser=False) == 1
