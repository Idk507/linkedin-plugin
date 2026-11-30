"""Offline test defaults: ordinary tests must never reach external services."""

import socket
from ipaddress import ip_address

import pytest

from linkedin_mcp import config, credential_lock, storage

SETTINGS = (*config.LOCAL_SETTINGS, *config.OAUTH_SETTINGS, "LINKEDIN_MCP_ENV_FILE")


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path_factory):
    """Never read the developer's settings files, credentials config or drafts."""
    for name in SETTINGS:
        # Setting first makes monkeypatch restore the variable after the test.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setenv("LINKEDIN_MCP_HOME", str(tmp_path_factory.mktemp("linkedin-home")))
    monkeypatch.setattr(config, "source_checkout", lambda: None)
    monkeypatch.setattr(storage, "source_checkout", lambda: None)
    lock = tmp_path_factory.mktemp("linkedin-lock") / "credential.lock"
    monkeypatch.setattr(credential_lock, "lock_path", lambda: lock)


@pytest.fixture(autouse=True)
def deny_network(monkeypatch):
    """Reject external sockets; allow loopback for Windows asyncio internals."""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def is_loopback(address):
        try:
            return isinstance(address, tuple) and ip_address(address[0]).is_loopback
        except ValueError:
            return False

    def connect(sock, address):
        if not is_loopback(address):
            raise AssertionError("External network access is disabled in offline tests")
        return original_connect(sock, address)

    def connect_ex(sock, address):
        if not is_loopback(address):
            raise AssertionError("External network access is disabled in offline tests")
        return original_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
