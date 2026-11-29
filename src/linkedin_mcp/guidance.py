"""Next-step text telling an assistant, and its user, how to resolve a state.

Commands here are for the user to run. No MCP tool performs sign-in, database
migration or approval decisions.
"""

import os
import re
from pathlib import Path

from linkedin_mcp.config import source_checkout

# Characters with no special meaning inside double quotes in PowerShell or sh.
_QUOTABLE = re.compile(r"[\w .,:@+=~()'\\/-]+")


def _quoted(value: str, placeholder: str) -> str:
    """Quote a configured value, or ask the user to type it if quoting is unsafe."""
    if _QUOTABLE.fullmatch(value) and not value.endswith("\\"):
        return f'"{value}"'
    return f'"<{placeholder}>"'


def cli_command(program: str, arguments: str) -> str:
    """Build a `uv run` command that works from any folder."""
    checkout = source_checkout()
    location = (
        f" --directory {_quoted(str(checkout), 'repository folder')}"
        if checkout is not None else ""
    )
    return f"uv run --frozen{location} {program} {arguments}"


SIGN_IN_STEP = (
    "Ask the user to sign in: run `uv run --frozen --no-dev uvicorn linkedin_mcp.auth_web:app "
    "--host 127.0.0.1 --port 8000 --no-access-log` in the repository folder, "
    "open http://localhost:8000/connect, then stop the app."
)


def approval_step(approval_id: str) -> str:
    """Tell the user how to review one request; assistants must not run it."""
    command = cli_command("linkedin-mcp-approve", f"-- {approval_id}")
    return (
        "The user, not the assistant, reviews this in their own terminal before it expires: "
        f"`{command}`. Then call preview_approved_publish. Nothing is sent to LinkedIn."
    )


def migration_step(database: str, owner: str) -> str:
    """Describe the owner-run, backed-up migration of an older database."""
    backup, attempt = f"{database}.backup", 1
    # Migration never overwrites a backup, so a retry needs an unused name.
    while Path(backup).exists():
        attempt += 1
        backup = f"{database}.backup{attempt}"
    command = cli_command(
        "linkedin-mcp-migrate",
        f"--database {_quoted(database, 'database path')} "
        f"--backup {_quoted(backup, 'new backup path')} "
        f"--legacy-account-id {_quoted(owner, 'account ID')}",
    )
    return (
        "Ask the user to stop every client using this server, read docs/GATE_B.md "
        f"and run: `{command}`. Replace any <placeholder> with the real value "
        "(health_check shows the database path). Do not run it without their approval."
    )


def storage_next_step(storage: dict[str, str | None]) -> str:
    """Explain what is needed before local draft tools can work."""
    state = storage["state"]
    if state in {"ready", "not_created"}:
        return "Local drafts are ready. Use create_linkedin_draft or list_linkedin_drafts."
    if state == "migration_required":
        owner = os.getenv("LINKEDIN_LOCAL_ACCOUNT_ID", "").strip() or "local-single-user"
        return migration_step(str(storage["path"]), owner)
    if state in {"choice_required", "config_invalid"}:
        return str(storage["detail"])
    return f"Ask the user to check the database at {storage['path']}."
