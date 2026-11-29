"""Offline tests for settings loading and database location rules."""

import os
from pathlib import Path

import pytest

from linkedin_mcp import auth_web, config, drafts, storage
from linkedin_mcp.errors import WorkflowError


def write_database_marker(root: Path) -> Path:
    """Create a stand-in for a database at the former relative location."""
    path = root / "data" / config.DATABASE_NAME
    path.parent.mkdir(parents=True)
    path.write_bytes(b"existing")
    return path


def test_default_data_home_is_in_user_home(monkeypatch, tmp_path):
    """Without an override the folder is fixed under the home directory."""
    monkeypatch.delenv("LINKEDIN_MCP_HOME")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert config.data_home() == tmp_path / ".linkedin-mcp"


def test_default_database_ignores_launch_folder(monkeypatch, tmp_path):
    """Every launch folder resolves to the same database."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()

    monkeypatch.chdir(first)
    created = drafts.create_draft("Shared across folders")
    monkeypatch.chdir(second)

    assert drafts.get_draft(created["id"])["content"] == "Shared across folders"
    assert storage.database_path() == config.data_home() / config.DATABASE_NAME
    assert not (first / "data").exists()


@pytest.mark.parametrize("setting", ["LINKEDIN_MCP_HOME", "LINKEDIN_DRAFT_DB"])
def test_relative_paths_are_rejected(monkeypatch, setting):
    """A relative path would differ between processes, so it fails closed."""
    monkeypatch.setenv(setting, "relative/location")

    with pytest.raises(WorkflowError) as error:
        storage.database_path()

    assert error.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize("location", ["launch_folder", "checkout"])
def test_earlier_database_requires_explicit_choice(monkeypatch, tmp_path, location):
    """An older database is reported and left untouched; nothing new appears."""
    root = tmp_path / "project"
    earlier = write_database_marker(root)
    if location == "launch_folder":
        monkeypatch.chdir(root)
    else:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(storage, "source_checkout", lambda: root)

    with pytest.raises(WorkflowError) as error:
        drafts.create_draft("Must not be written")

    assert error.value.code == "DATABASE_CHOICE_REQUIRED"
    assert str(earlier.resolve()) in str(error.value)
    assert earlier.read_bytes() == b"existing"
    assert not (config.data_home() / config.DATABASE_NAME).exists()


def test_explicit_choice_overrides_earlier_database(monkeypatch, tmp_path):
    """Naming a database settles the choice."""
    write_database_marker(tmp_path)
    monkeypatch.chdir(tmp_path)
    chosen = tmp_path / "chosen.db"
    monkeypatch.setenv("LINKEDIN_DRAFT_DB", str(chosen))

    assert storage.database_path() == chosen


def test_data_home_database_is_not_reported_as_earlier(monkeypatch, tmp_path):
    """The current default is never treated as a conflicting old database."""
    current = write_database_marker(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LINKEDIN_MCP_HOME", str(current.parent))

    assert storage.database_path() == current


def test_settings_priority(monkeypatch, tmp_path):
    """Process values win, then the explicit file, data folder and checkout."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    explicit = tmp_path / "explicit.env"
    explicit.write_text("LINKEDIN_LOCAL_ACCOUNT_ID=explicit\n", encoding="utf-8")
    (config.data_home() / ".env").write_text(
        "LINKEDIN_LOCAL_ACCOUNT_ID=home\nLINKEDIN_DRAFT_DB=\n", encoding="utf-8"
    )
    (checkout / ".env").write_text(
        f"LINKEDIN_DRAFT_DB={tmp_path / 'checkout.db'}\n", encoding="utf-8"
    )
    monkeypatch.setattr(config, "source_checkout", lambda: checkout)
    monkeypatch.setenv("LINKEDIN_MCP_ENV_FILE", str(explicit))

    config.load_settings()

    assert os.environ["LINKEDIN_LOCAL_ACCOUNT_ID"] == "explicit"
    assert os.environ["LINKEDIN_DRAFT_DB"] == str(tmp_path / "checkout.db")

    monkeypatch.setenv("LINKEDIN_LOCAL_ACCOUNT_ID", "process")
    config.load_settings()

    assert os.environ["LINKEDIN_LOCAL_ACCOUNT_ID"] == "process"


def test_oauth_settings_load_only_on_request():
    """The server must not pull the client secret into its environment."""
    (config.data_home() / ".env").write_text(
        "\ufeffLINKEDIN_LOCAL_ACCOUNT_ID=owner\n"
        "LINKEDIN_CLIENT_SECRET=fake-test-secret\n"
        "UNRELATED_SETTING=ignored\n",
        encoding="utf-8",
    )

    config.load_settings()

    assert os.environ["LINKEDIN_LOCAL_ACCOUNT_ID"] == "owner"
    assert "LINKEDIN_CLIENT_SECRET" not in os.environ
    assert "UNRELATED_SETTING" not in os.environ

    config.load_settings(include_oauth=True)

    assert os.environ["LINKEDIN_CLIENT_SECRET"] == "fake-test-secret"


def test_sign_in_app_reads_shared_settings():
    """The sign-in app finds its settings in the data folder."""
    (config.data_home() / ".env").write_text(
        "LINKEDIN_CLIENT_ID=fake-id\n"
        "LINKEDIN_CLIENT_SECRET=fake-test-secret\n"
        "LINKEDIN_REDIRECT_URI=http://localhost:8000/auth/linkedin/callback\n",
        encoding="utf-8",
    )

    client_id, _, _, scopes = auth_web.get_config()

    assert client_id == "fake-id"
    assert scopes == "openid profile email"


def test_missing_explicit_settings_file_fails(monkeypatch, tmp_path):
    """A mistyped settings path must not be silently skipped."""
    monkeypatch.setenv("LINKEDIN_MCP_ENV_FILE", str(tmp_path / "missing.env"))

    with pytest.raises(WorkflowError) as error:
        config.load_settings()

    assert error.value.code == "CONFIG_INVALID"


def test_non_utf8_settings_file_fails_safely():
    """An encoding problem reports the file without exposing its content."""
    (config.data_home() / ".env").write_bytes(
        "LINKEDIN_CLIENT_SECRET=fake-test-secret".encode("utf-16")
    )

    with pytest.raises(WorkflowError) as error:
        config.load_settings()

    assert error.value.code == "CONFIG_INVALID"
    assert "fake-test-secret" not in str(error.value)
