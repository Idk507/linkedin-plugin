"""One error shape for every MCP tool: `CODE: message. Next step: ...`."""

import functools
import logging
import re
import secrets
import sqlite3
from typing import Any, Callable, ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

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
    "DRAFT_INTEGRITY_ERROR": "Do not use this text. Tell the user the stored draft looks damaged.",
    "STORAGE_NOT_READY": "Call health_check and resolve the storage state it reports.",
    "DATABASE_BUSY": "Wait a few seconds and retry.",
    "INVALID_ARGUMENT": "Correct the arguments to match the tool's input schema.",
    "DATABASE_CHOICE_REQUIRED": "Ask the user to choose the database as described, then restart.",
    "SCHEMA_UNSUPPORTED": "Ask the user to check the database shown by health_check. Do not edit it.",
}
ARGUMENT_CODES = {"content": "INVALID_CONTENT", "limit": "INVALID_LIMIT"}


def new_operation_id() -> str:
    """Identify one failure in both the client message and the server log."""
    return secrets.token_hex(6)


def _next_step(code: str, arguments: dict[str, Any]) -> str:
    """Choose guidance for a failure, using only validated tool arguments."""
    if code == "MIGRATION_REQUIRED":
        return storage_next_step(storage_status())
    approval_id = str(arguments.get("approval_id", ""))
    # APPROVAL_REQUIRED is raised only after the request was found.
    if code == "APPROVAL_REQUIRED" and re.fullmatch(r"[A-Za-z0-9_-]+", approval_id):
        return approval_step(approval_id)
    return NEXT_STEPS.get(code, "")


def _failure(
    tool: str, code: str, message: str, arguments: dict[str, Any], cause: str = "",
) -> ToolError:
    """Log the failure and format the error returned with `isError` set."""
    operation = new_operation_id()
    logger.warning("operation=%s tool=%s code=%s %s", operation, tool, code, cause)
    step = _next_step(code, arguments)
    suffix = f" Next step: {step}" if step else ""
    return ToolError(f"{code}: {message.rstrip('.')}.{suffix} [operation {operation}]")


def invalid_arguments(tool: str, error: ValidationError) -> ToolError:
    """Report schema violations by field name, never echoing the rejected values."""
    problems = {".".join(str(part) for part in item["loc"]): item["msg"] for item in error.errors()}
    code = next(
        (ARGUMENT_CODES[name] for name in problems if name in ARGUMENT_CODES), "INVALID_ARGUMENT"
    )
    message = "; ".join(f"{name}: {text}" for name, text in sorted(problems.items()))
    return _failure(tool, code, message, {})


def reports_errors(function: Callable[Params, Result]) -> Callable[Params, Result]:
    """Translate failures without leaking credentials or raw system error text."""

    @functools.wraps(function)
    def wrapper(*args: Params.args, **kwargs: Params.kwargs) -> Result:
        name = function.__name__
        try:
            return function(*args, **kwargs)
        except (WorkflowError, LinkedInAPIError) as exc:
            raise _failure(name, exc.code, str(exc), kwargs) from None
        except CredentialStoreError as exc:
            raise _failure(name, "CREDENTIAL_UNAVAILABLE", str(exc), kwargs) from None
        except sqlite3.OperationalError as exc:
            busy = "locked" in str(exc) or "busy" in str(exc)
            code = "DATABASE_BUSY" if busy else "STORAGE_ERROR"
            message = (
                "Another process is using the database" if busy
                else "Local storage could not be read or written"
            )
            raise _failure(name, code, message, kwargs, type(exc).__name__) from None
        except (sqlite3.Error, OSError) as exc:
            message = "Local storage could not be read or written"
            raise _failure(name, "STORAGE_ERROR", message, kwargs, type(exc).__name__) from None
        except Exception as exc:
            message = "The tool could not complete"
            raise _failure(name, "INTERNAL_ERROR", message, kwargs, type(exc).__name__) from None

    return wrapper
