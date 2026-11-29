"""One error shape for every MCP tool: `CODE: message. Next step: ...`."""

import functools
import logging
import re
import sqlite3
from typing import Any, Callable, ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from linkedin_mcp.credential_store import CredentialStoreError
from linkedin_mcp.guidance import SIGN_IN_STEP, approval_step, storage_next_step
from linkedin_mcp.linkedin_client import LinkedInAPIError
from linkedin_mcp.storage import WorkflowError, storage_status

logger = logging.getLogger(__name__)

Params = ParamSpec("Params")
Result = TypeVar("Result")

NEXT_STEPS = {
    "DRAFT_NOT_FOUND": "Call list_linkedin_drafts to find the draft ID.",
    "DRAFT_REVISION_CONFLICT": "Call get_linkedin_draft and retry with the current revision.",
    "INVALID_CONTENT": "Provide non-empty text of at most 3000 characters.",
    "INVALID_LIMIT": "Use a limit from 1 to 100.",
    "APPROVAL_NOT_FOUND": "Check the approval ID or call request_publish_approval.",
    "APPROVAL_EXPIRED": "Call request_publish_approval to start a new review.",
    "APPROVAL_NOT_PENDING": "Call get_publish_approval_status to see the decision.",
    "APPROVAL_REVIEW_REQUIRED": "Call request_publish_approval to start a new review.",
    "APPROVAL_INTEGRITY_ERROR": "Do not use this approval. Tell the user.",
    "INVALID_ACCOUNT": "Ask the user to fix LINKEDIN_LOCAL_ACCOUNT_ID and restart.",
    "CONFIG_INVALID": "Ask the user to fix the setting and restart.",
    "NOT_CONNECTED": SIGN_IN_STEP,
    "UPSTREAM_FORBIDDEN": "The app lacks permission for this request. Do not retry.",
    "RATE_LIMITED": "LinkedIn limited the request. Try again later.",
    "LINKEDIN_REQUEST_FAILED": "Try again later and tell the user if it keeps failing.",
    "CREDENTIAL_UNAVAILABLE": "Ask the user to check the OS credential store and sign in again.",
    "STORAGE_ERROR": "Call health_check for the database location and state.",
    "INTERNAL_ERROR": "Tell the user and check the server log.",
}


def _next_step(code: str, arguments: dict[str, Any]) -> str:
    """Choose guidance for a failure, using only validated tool arguments."""
    if code == "MIGRATION_REQUIRED":
        return storage_next_step(storage_status())
    approval_id = str(arguments.get("approval_id", ""))
    # APPROVAL_REQUIRED is raised only after the request was found.
    if code == "APPROVAL_REQUIRED" and re.fullmatch(r"[A-Za-z0-9_-]+", approval_id):
        return approval_step(approval_id)
    return NEXT_STEPS.get(code, "")


def _failure(code: str, message: str, arguments: dict[str, Any]) -> ToolError:
    """Format the error returned to the client with `isError` set."""
    step = _next_step(code, arguments)
    suffix = f" Next step: {step}" if step else ""
    return ToolError(f"{code}: {message.rstrip('.')}.{suffix}")


def reports_errors(function: Callable[Params, Result]) -> Callable[Params, Result]:
    """Translate failures without leaking credentials or raw system error text."""

    @functools.wraps(function)
    def wrapper(*args: Params.args, **kwargs: Params.kwargs) -> Result:
        try:
            return function(*args, **kwargs)
        except (WorkflowError, LinkedInAPIError) as exc:
            logger.warning("%s failed: %s", function.__name__, exc.code)
            raise _failure(exc.code, str(exc), kwargs) from None
        except CredentialStoreError as exc:
            logger.warning("%s failed: credential store", function.__name__)
            raise _failure("CREDENTIAL_UNAVAILABLE", str(exc), kwargs) from None
        except (sqlite3.Error, OSError) as exc:
            logger.warning("%s failed: %s", function.__name__, type(exc).__name__)
            message = "Local storage could not be read or written"
            raise _failure("STORAGE_ERROR", message, kwargs) from None
        except Exception as exc:
            logger.error("%s failed: %s", function.__name__, type(exc).__name__)
            raise _failure("INTERNAL_ERROR", "The tool could not complete", kwargs) from None

    return wrapper
