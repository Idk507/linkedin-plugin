"""Entry point for the LinkedIn MCP server."""

import logging
from importlib import metadata
from typing import Annotated, Any, cast

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult, ToolAnnotations
from pydantic import Field, StringConstraints, ValidationError

from linkedin_mcp import schemas
from linkedin_mcp.approvals import create_approval, dry_run_publish, get_approval
from linkedin_mcp.author_identity import diagnose_author_identity
from linkedin_mcp.capabilities import get_capability_manifest
from linkedin_mcp.config import load_settings
from linkedin_mcp.credential_store import load_token
from linkedin_mcp.drafts import create_draft, delete_draft, get_draft, list_drafts, update_draft
from linkedin_mcp.guidance import SIGN_IN_STEP, approval_step, storage_next_step
from linkedin_mcp.linkedin_client import LinkedInAPIError
from linkedin_mcp.linkedin_client import get_my_profile as fetch_linkedin_profile
from linkedin_mcp.posting import prepare_post
from linkedin_mcp.storage import WorkflowError, storage_status
from linkedin_mcp.tool_errors import (
    NEXT_STEPS,
    invalid_arguments,
    new_operation_id,
    reports_errors,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[logging.StreamHandler()],
)

logger = logging.getLogger(__name__)

# Clients may truncate this text, so what matters most comes first.
INSTRUCTIONS = """Local LinkedIn assistant: basic profile read and post drafts. It CANNOT publish, \
comment, react, message, search or read the feed; never tell the user something was posted. To \
post, call prepare_linkedin_post and show the user that exact text with its warnings and \
publish_steps so they publish it themselves; never post it with browser or other tools. Call health_check if anything fails.

Drafts: create_linkedin_draft, list_linkedin_drafts, get_linkedin_draft, \
update_linkedin_draft (pass the current revision), delete_linkedin_draft (only when asked).

LinkedIn account: get_linkedin_connection_status (local check), get_my_profile (calls LinkedIn). \
Sign-in is done by the user; relay the next step from the tool result.

Offline approval preview (sends nothing): request_publish_approval, then the USER runs the \
approval command in their own terminal, then preview_approved_publish. Never run the approval \
command or decide an approval yourself.

Errors read `CODE: message. Next step: ...`. Follow the next step."""


def _version() -> str:
    """Report the installed package version."""
    try:
        return metadata.version("linkedin-mcp-assistant")
    except metadata.PackageNotFoundError:
        return "unknown"


class LinkedInServer(MCPServer):
    """Give schema violations the same error shape as every other failure."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(exc, UnexpectedToolError) or not isinstance(cause, ValidationError):
                raise
            raise invalid_arguments(name, cause) from cause


mcp = LinkedInServer("LinkedIn MCP Assistant", instructions=INSTRUCTIONS, version=_version())


def _local_read(title: str) -> ToolAnnotations:
    """Annotate a tool that reads local state only."""
    return ToolAnnotations(title=title, read_only_hint=True, open_world_hint=False)


def _remote_read(title: str) -> ToolAnnotations:
    """Annotate a tool that reads from LinkedIn."""
    return ToolAnnotations(title=title, read_only_hint=True, open_world_hint=True)


def _local_write(title: str, *, destructive: bool = False, idempotent: bool = False) -> ToolAnnotations:
    """Annotate a tool that changes local state."""
    return ToolAnnotations(
        title=title, read_only_hint=False, destructive_hint=destructive,
        idempotent_hint=idempotent, open_world_hint=False,
    )


DraftId = Annotated[str, Field(min_length=1, description="Draft ID from list_linkedin_drafts.")]
ApprovalId = Annotated[str, Field(min_length=1, description="ID from request_publish_approval.")]
Content = Annotated[
    str,
    # Surrounding whitespace is removed before the length limits apply.
    StringConstraints(strip_whitespace=True, min_length=1, max_length=3000),
    Field(description="Full post text, at most 3000 characters after trimming. Replaces any earlier text."),
]


@mcp.tool(annotations=_local_read("Check server and setup"))
@reports_errors
def health_check() -> schemas.Health:
    """Check the local server and draft storage; call this first when something fails.

    Makes no LinkedIn request and does not read credentials.
    """
    storage = storage_status()
    return {
        "service": "linkedin-mcp",
        "status": "healthy" if storage["state"] in {"ready", "not_created"} else "degraded",
        "version": _version(),
        "publishing": "not_available",
        "database_state": str(storage["state"]),
        "database_path": storage["path"],
        "next_step": storage_next_step(storage),
    }


@mcp.tool(annotations=_local_read("List capabilities"))
@reports_errors
def get_account_capabilities() -> schemas.Capabilities:
    """List which features work now, based on stored OAuth scopes and local storage.

    Makes no LinkedIn request.
    """
    return cast(schemas.Capabilities, get_capability_manifest())


@mcp.tool(annotations=_local_read("Connection status"))
@reports_errors
def get_linkedin_connection_status() -> schemas.ConnectionStatus:
    """Report whether unexpired local credentials exist, without calling LinkedIn."""
    credential = load_token()
    if not credential:
        return {
            "connected": False,
            "reason": "Not connected or authorization expired",
            "next_step": SIGN_IN_STEP,
        }
    return {"connected": True, "granted_scope": str(credential.get("scope", ""))}


@mcp.tool(annotations=_remote_read("Read my profile"))
@reports_errors
def get_my_profile() -> schemas.Profile:
    """Read the signed-in member's basic profile, including email, from LinkedIn."""
    return cast(schemas.Profile, fetch_linkedin_profile())


@mcp.tool(annotations=_remote_read("Test LinkedIn sign-in"))
@reports_errors
def verify_linkedin_connection() -> schemas.Verification:
    """Test the sign-in against LinkedIn without returning profile data."""
    try:
        profile = fetch_linkedin_profile()
    except LinkedInAPIError as exc:
        operation = new_operation_id()
        logger.warning("operation=%s tool=verify_linkedin_connection code=%s", operation, exc.code)
        result: schemas.Verification = {
            "connected": False,
            "verified": False,
            "provider": "linkedin",
            "message": f"LinkedIn API verification failed ({exc.code}) [operation {operation}]",
            "next_step": NEXT_STEPS[exc.code],
        }
        return result
    return {
        "connected": True,
        "verified": True,
        "provider": "linkedin",
        "profile_id_present": bool(profile.get("id")),
        "message": "LinkedIn API authentication successful",
    }


@mcp.tool(annotations=_local_write("Save new draft"))
@reports_errors
def create_linkedin_draft(content: Content) -> schemas.Draft:
    """Save a new post draft on this machine. Does not publish."""
    return cast(schemas.Draft, create_draft(content))


@mcp.tool(annotations=_local_read("Read draft"))
@reports_errors
def get_linkedin_draft(draft_id: DraftId) -> schemas.Draft:
    """Read one local draft, including its text and current revision."""
    return cast(schemas.Draft, get_draft(draft_id))


@mcp.tool(annotations=_local_read("List drafts"))
@reports_errors
def list_linkedin_drafts(
    limit: Annotated[int, Field(ge=1, le=100, description="Maximum drafts to return.")] = 20,
) -> schemas.DraftList:
    """List local drafts, most recently updated first. Does not read LinkedIn posts."""
    found = cast(list[schemas.Draft], list_drafts(limit))
    return {"drafts": found, "count": len(found)}


@mcp.tool(annotations=_local_write("Replace draft text", destructive=True))
@reports_errors
def update_linkedin_draft(
    draft_id: DraftId,
    content: Content,
    expected_revision: Annotated[int, Field(
        ge=1, description="Revision you last read; the update fails if the draft changed since.",
    )],
) -> schemas.Draft:
    """Replace a draft's text and create a new revision."""
    return cast(schemas.Draft, update_draft(draft_id, content, expected_revision))


@mcp.tool(annotations=_local_write("Delete draft", destructive=True))
@reports_errors
def delete_linkedin_draft(draft_id: DraftId) -> schemas.DeletedDraft:
    """Delete a local draft when the user asks. Does not delete anything on LinkedIn."""
    return cast(schemas.DeletedDraft, delete_draft(draft_id))


@mcp.tool(annotations=_local_read("Prepare post for manual publishing"))
@reports_errors
def prepare_linkedin_post(draft_id: DraftId) -> schemas.PreparedPost:
    """Get a draft's exact final text, length checks and steps for the user to post it.

    Use when the user wants to post. Show the user the text unchanged, then every warning and
    publish step. Publishes nothing and contacts nothing.
    """
    return cast(schemas.PreparedPost, prepare_post(draft_id))


def _approval_result(approval: dict[str, Any]) -> schemas.Approval:
    """Add the next action for the current approval state."""
    status = approval["status"]
    if status == "PENDING":
        step = approval_step(approval["id"])
    elif status == "APPROVED":
        step = "Call preview_approved_publish. Nothing will be sent to LinkedIn."
    else:
        step = "Call request_publish_approval to start a new review."
    return cast(schemas.Approval, {**approval, "next_step": step})


@mcp.tool(annotations=_local_write("Request review"))
@reports_errors
def request_publish_approval(draft_id: DraftId) -> schemas.Approval:
    """Start a 15-minute offline review of a draft. The user decides; nothing is published."""
    return _approval_result(create_approval(draft_id))


@mcp.tool(annotations=_local_write("Check review status", idempotent=True))
@reports_errors
def get_publish_approval_status(approval_id: ApprovalId) -> schemas.Approval:
    """Read a review's status, recording expiry. Never makes a decision."""
    return _approval_result(get_approval(approval_id))


@mcp.tool(annotations=_local_write("Preview approved draft", idempotent=True))
@reports_errors
def preview_approved_publish(approval_id: ApprovalId) -> schemas.PublishPreview:
    """Preview an approved draft offline. Sends nothing to LinkedIn and publishes nothing."""
    return cast(schemas.PublishPreview, dry_run_publish(approval_id))


@mcp.tool(annotations=_remote_read("Diagnose author identity"))
@reports_errors
def check_linkedin_author_identity() -> schemas.AuthorIdentity:
    """Developer diagnostic: probe whether LinkedIn exposes the author ID needed to publish.

    Read-only. Never creates, changes or deletes a post.
    """
    return cast(schemas.AuthorIdentity, diagnose_author_identity())


@mcp.prompt(title="Connect LinkedIn")
def connect_linkedin() -> str:
    """Check setup and guide the user through anything missing."""
    return (
        "Check my LinkedIn MCP setup with health_check and get_linkedin_connection_status. "
        "Tell me what works and give me the exact next step for anything that does not. "
        "Do not run sign-in or migration commands without asking me."
    )


@mcp.prompt(title="Draft a LinkedIn post")
def draft_linkedin_post(
    topic: Annotated[str, Field(description="What the post should be about.")],
) -> str:
    """Write, save and refine a post draft."""
    return (
        f"Draft a LinkedIn post about: {topic}\n\n"
        "Do not invent facts about me. Save the draft with create_linkedin_draft, show me the "
        "text and apply my changes with update_linkedin_draft. When I am happy, call "
        "prepare_linkedin_post and give me that exact text and its steps so I can post it "
        "myself; this server cannot publish it."
    )


def main() -> None:
    """Load local settings and serve MCP over stdio."""
    try:
        load_settings()
    except WorkflowError as exc:
        logger.error("%s: %s", exc.code, exc)
        raise SystemExit(1) from None
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
