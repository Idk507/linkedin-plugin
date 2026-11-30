"""Regression tests for review findings raised after the phase pull requests."""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_auth import FakeLinkedIn, browser, finish, linkedin, saved_record, start, store  # noqa: F401
from test_storage_migration import legacy_database  # noqa: F401

from linkedin_mcp import (
    approvals,
    auth_cli,
    auth_web,
    config,
    credential_store,
    drafts,
    posting,
    storage,
    textsafety,
    tool_errors,
)
from linkedin_mcp.errors import WorkflowError


def test_reading_creates_no_database():
    path = config.data_home() / config.DATABASE_NAME

    assert drafts.list_drafts() == []
    with pytest.raises(WorkflowError, match="not found"):
        posting.prepare_post("missing")

    assert not path.exists()


@pytest.mark.parametrize("posix,expected", [(True, {0o700, 0o600}), (False, set())])
def test_default_location_is_owner_only_on_posix(monkeypatch, posix, expected):
    modes: list[int] = []
    monkeypatch.setattr(storage, "POSIX", posix)
    monkeypatch.setattr(storage.os, "chmod", lambda path, mode: modes.append(mode))

    drafts.create_draft("Private")

    assert set(modes) == expected


def test_chosen_folder_is_not_repermissioned(monkeypatch, tmp_path):
    changed: list[object] = []
    monkeypatch.setattr(storage, "POSIX", True)
    monkeypatch.setattr(storage.os, "chmod", lambda path, mode: changed.append(path))
    monkeypatch.setenv("LINKEDIN_DRAFT_DB", str(tmp_path / "chosen.db"))

    drafts.create_draft("Private")

    assert tmp_path not in changed


def test_failed_backup_leaves_nothing_and_can_be_retried(legacy_database, tmp_path, monkeypatch):  # noqa: F811
    folder = tmp_path / "backups"
    backup = folder / "backup.db"
    publish = "link" if storage.POSIX else "rename"

    def fail(*_):
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(storage.os, publish, fail)
        with pytest.raises(OSError, match="disk full"):
            storage.migrate_legacy_database(legacy_database, backup, "legacy-owner")
    assert list(folder.iterdir()) == []

    storage.migrate_legacy_database(legacy_database, backup, "legacy-owner")

    assert [item.name for item in folder.iterdir()] == ["backup.db"]
    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT content FROM drafts").fetchone() == ("Existing content",)


def test_busy_database_has_its_own_code():
    @tool_errors.reports_errors
    def busy() -> None:
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(Exception, match="^DATABASE_BUSY: .*retry"):
        busy()


@pytest.mark.parametrize("text", [
    "#### Deep heading", "an _italic_ word", "an *italic* word", "run `uv sync` now",
    "see [the docs](https://example.com)", "__strong__",
])
def test_more_markdown_is_reported(text):
    warnings = posting.prepare_post(drafts.create_draft(text)["id"])["warnings"]

    assert any("Markdown" in warning for warning in warnings)


@pytest.mark.parametrize("text", [
    "- first point\n- second point", "snake_case_name and @my_handle", "#python #ai",
    "2 * 3 * 4", "https://example.com/a_b_c", "rated * by users",
])
def test_ordinary_text_is_not_called_markdown(text):
    assert posting.prepare_post(drafts.create_draft(text)["id"])["warnings"] == []


@pytest.mark.parametrize("code", [0x034F, 0x3164, 0x00A0, 0x2003, 0xFE00, 0x2800, 0xE0101])
def test_more_invisible_characters_are_found(code):
    text = f"a{chr(code)}b"

    assert textsafety.hidden_characters(text) == [f"U+{code:04X}"]
    assert textsafety.visible(text) == f"a<U+{code:04X}>b"


def test_ordinary_spaces_and_emoji_selectors_pass():
    assert textsafety.hidden_characters(f"I {chr(0x2764)}{chr(0xFE0F)} this\n\tline") == []


def test_utf16_limit_is_reported_separately():
    prepared = posting.prepare_post(drafts.create_draft(chr(0x1F680) * 1600)["id"])

    assert prepared["within_limit"] is True and prepared["within_utf16_limit"] is False


@pytest.mark.parametrize("name,value", [
    ("LINKEDIN_REDIRECT_URI", "http://localhost:0/auth/linkedin/callback"),
    ("LINKEDIN_REDIRECT_URI", "http://localhost:8000/auth/linkedin/callback#part"),
    ("LINKEDIN_REDIRECT_URI", "http://localhost:8000/auth/linkedin/callback#"),
    ("LINKEDIN_SCOPES", "profile email"),
])
def test_configuration_that_cannot_complete_is_refused(linkedin, monkeypatch, name, value):  # noqa: F811
    monkeypatch.setenv(name, value)

    assert browser().get("/connect").status_code == 500


def test_simultaneous_callbacks_exchange_one_code(linkedin):  # noqa: F811
    client = browser()
    state = start(client)
    barrier = Barrier(4)

    def call(_):
        barrier.wait()
        return finish(client, state).status_code

    with ThreadPoolExecutor(4) as pool:
        statuses = sorted(pool.map(call, range(4)))

    assert statuses.count(200) == 1
    assert linkedin.requests.count(auth_web.TOKEN_URL) == 1


def test_review_made_during_account_switch_is_expired(linkedin, monkeypatch):  # noqa: F811
    created: list[str] = []
    save = auth_web.save_token

    def save_after_new_review(token, subject):
        draft = drafts.create_draft("Raced")
        created.append(approvals.create_approval(draft["id"])["id"])
        save(token, subject)

    monkeypatch.setattr(auth_web, "save_token", save_after_new_review)
    client = browser()

    assert finish(client, start(client)).status_code == 200
    assert approvals.get_approval(created[0])["status"] == "EXPIRED"


def test_failed_second_sweep_removes_the_credential(linkedin, store, monkeypatch):  # noqa: F811
    calls: list[int] = []

    def expire():
        calls.append(1)
        if len(calls) == 2:
            raise WorkflowError("STORAGE_NOT_READY", "Storage changed")
        return 0

    monkeypatch.setattr(auth_web, "expire_open_approvals", expire)
    client = browser()

    assert finish(client, start(client)).status_code == 409
    assert not store


def test_disconnect_works_with_unreadable_settings(store, monkeypatch, tmp_path, capsys):  # noqa: F811
    credential_store.save_token({"access_token": "old", "expires_in": 60}, "member-a")
    monkeypatch.setenv("LINKEDIN_MCP_ENV_FILE", str(tmp_path / "missing.env"))
    monkeypatch.setattr("sys.argv", ["linkedin-mcp-auth", "disconnect"])

    assert auth_cli.main() == 1

    assert not store
    output = capsys.readouterr()
    assert "removed" in output.out and "not expired" in output.err
    assert os.environ["LINKEDIN_MCP_ENV_FILE"]


def test_rollback_keeps_a_newer_credential(linkedin, store, monkeypatch):  # noqa: F811
    """Another sign-in process saved its token before this one rolled back."""
    calls: list[int] = []

    def expire():
        calls.append(1)
        if len(calls) == 2:
            newer = {"access_token": "newer-fake-token", "expires_in": 60}
            credential_store.save_token(newer, "member-b")
            raise WorkflowError("STORAGE_NOT_READY", "Storage changed")
        return 0

    monkeypatch.setattr(auth_web, "expire_open_approvals", expire)
    client = browser()

    assert finish(client, start(client)).status_code == 409
    assert saved_record(store)["subject"] == "member-b"

