"""Next-step text telling an assistant, and its user, how to resolve a state.

Commands here are for the user to run. No MCP tool performs sign-in, database
migration or approval decisions.
"""

import os

from linkedin_mcp.config import source_checkout


def cli_command(program: str, arguments: str) -> str:
    """Build a `uv run` command that works from any folder."""
    checkout = source_checkout()
    location = f' --directory "{checkout}"' if checkout is not None else ""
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
    command = cli_command(
        "linkedin-mcp-migrate",
        f'--database "{database}" --backup "{database}.backup" --legacy-account-id "{owner}"',
    )
    return (
        "Ask the user to stop every client using this server, read docs/GATE_B.md "
        f"and run: `{command}`. Do not run it without their approval."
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
