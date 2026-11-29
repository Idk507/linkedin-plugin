
"""Dynamic LinkedIn capabilities based on local OAuth credentials."""

import re
from typing import Any

from linkedin_mcp.credential_store import load_token
from linkedin_mcp.guidance import SIGN_IN_STEP, storage_next_step
from linkedin_mcp.storage import storage_status


def parse_scopes(raw_scopes: str) -> set[str]:
    """Normalize LinkedIn OAuth scopes into a set.

    Handles both comma-separated and whitespace-separated
    scope values returned by OAuth providers.
    """
    return {
        value
        for value in re.split(r"[,\s]+", raw_scopes.strip())
        if value
    }


def get_capability_manifest() -> dict[str, Any]:
    """Build a permission-aware LinkedIn capability manifest.

    A stored token is not proof that every requested LinkedIn
    API endpoint is authorized. Each remote action still needs
    its own authorization and API-level verification.
    """
    credential = load_token()
    authenticated = credential is not None

    granted_scopes = parse_scopes(
        str(credential.get("scope", "")) if credential else ""
    )

    def capability(scope: str) -> dict[str, Any]:
        """Describe whether a required OAuth scope is present."""
        available = authenticated and scope in granted_scopes

        if available:
            reason = "Required OAuth scope is present"
        elif not authenticated:
            reason = f"Not connected or authorization expired. {SIGN_IN_STEP}"
        else:
            reason = f"The {scope} OAuth scope was not granted"
        return {
            "required_scope": scope,
            "available": available,
            "reason": reason,
        }

    storage = storage_status()
    drafts_usable = storage["state"] in {"ready", "not_created"}

    return {
        "provider": "linkedin",
        "authenticated": authenticated,
        "granted_scopes": sorted(granted_scopes),
        "capabilities": {
            "profile_read": capability("profile"),
            "post_publish": {
                **capability("w_member_social"),
                "reason": (
                    "Publishing tool is not implemented"
                    if "w_member_social" in granted_scopes
                    else "w_member_social permission is not granted"
                ),
                "available": False,
            },
            "post_history_read": {
                "required_scope": "r_member_social",
                "available": False,
                "reason": (
                    "Restricted permission and read tool "
                    "not implemented"
                ),
            },
            "assisted_posting": {
                "required_scope": None,
                "available": drafts_usable,
                "reason": (
                    "Prepare a draft; the user publishes it on LinkedIn"
                    if drafts_usable
                    else storage_next_step(storage)
                ),
            },
            "draft_local": {
                "required_scope": None,
                "available": drafts_usable,
                "reason": (
                    "Local drafts are available"
                    if drafts_usable
                    else storage_next_step(storage)
                ),
            },
        },
    }
