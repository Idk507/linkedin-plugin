"""Settings shared by the MCP server, the sign-in app and the local CLIs.

No location here depends on the directory a client launches a process from.
This module never touches the OS keyring or performs network operations.
"""

import os
from pathlib import Path

from dotenv import dotenv_values

from linkedin_mcp.errors import WorkflowError

DATA_DIR_NAME = ".linkedin-mcp"
DATABASE_NAME = "linkedin_drafts.db"

LOCAL_SETTINGS = ("LINKEDIN_DRAFT_DB", "LINKEDIN_LOCAL_ACCOUNT_ID")
OAUTH_SETTINGS = (
    "LINKEDIN_CLIENT_ID",
    "LINKEDIN_CLIENT_SECRET",
    "LINKEDIN_REDIRECT_URI",
    "LINKEDIN_SCOPES",
)


def absolute_path(setting: str, value: str) -> Path:
    """Accept only absolute configured paths, so every process agrees."""
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise WorkflowError("CONFIG_INVALID", f"{setting} must be an absolute path, got: {value}")
    return path


def data_home() -> Path:
    """Return the per-user folder for local data and the optional `.env`.

    The default sits directly in the home folder because packaged Windows
    applications may redirect writes under AppData to a private location.
    """
    override = os.getenv("LINKEDIN_MCP_HOME", "").strip()
    if override:
        return absolute_path("LINKEDIN_MCP_HOME", override)
    return Path.home() / DATA_DIR_NAME


def source_checkout() -> Path | None:
    """Return the repository root when running from a source checkout."""
    root = Path(__file__).resolve().parents[2]
    return root if (root / "pyproject.toml").is_file() else None


def env_files() -> list[Path]:
    """List candidate settings files, highest priority first."""
    files: list[Path] = []
    explicit = os.getenv("LINKEDIN_MCP_ENV_FILE", "").strip()
    if explicit:
        path = absolute_path("LINKEDIN_MCP_ENV_FILE", explicit)
        if not path.is_file():
            raise WorkflowError("CONFIG_INVALID", f"LINKEDIN_MCP_ENV_FILE does not exist: {path}")
        files.append(path)
    files.append(data_home() / ".env")
    checkout = source_checkout()
    if checkout is not None:
        files.append(checkout / ".env")
    return files


def load_settings(*, include_oauth: bool = False) -> None:
    """Fill unset process variables from the settings files.

    Non-empty process variables always win. OAuth client settings are loaded
    only on request, so the MCP server process never reads the client secret
    into its environment.
    """
    wanted = LOCAL_SETTINGS + (OAUTH_SETTINGS if include_oauth else ())
    for path in env_files():
        if not path.is_file():
            continue
        try:
            values = dotenv_values(path, encoding="utf-8-sig")
        except (OSError, UnicodeError):
            raise WorkflowError(
                "CONFIG_INVALID", f"Settings file is not readable UTF-8 text: {path}"
            ) from None
        for name in wanted:
            value = (values.get(name) or "").strip()
            if value and not os.environ.get(name, "").strip():
                os.environ[name] = value
