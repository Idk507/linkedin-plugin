
"""Local credential storage for one LinkedIn account.

Development-only implementation. Multi-user deployments require
authenticated per-user storage and encrypted database records.
"""

import json
import time
from typing import Any

import keyring
import keyring.errors

from linkedin_mcp.credential_lock import credential_lock
from linkedin_mcp.errors import CredentialStoreError

SERVICE = "linkedin-mcp-local"
ACCOUNT = "personal-linkedin-token"


def save_token(token_response: dict[str, Any], subject: str) -> None:
    """Store a LinkedIn token, its expiry and the verified account subject."""
    access_token = token_response.get("access_token")

    if not isinstance(access_token, str) or not access_token:
        raise ValueError("LinkedIn did not return an access token")

    lifetime = token_response.get("expires_in")
    if not isinstance(lifetime, int) or isinstance(lifetime, bool) or lifetime <= 0:
        raise ValueError("LinkedIn did not return a usable token lifetime")

    if not subject:
        raise ValueError("A verified account subject is required")

    record = {
        "access_token": access_token,
        "expires_at": time.time() + lifetime,
        "scope": token_response.get("scope", ""),
        "subject": subject,
    }

    with credential_lock():
        try:
            keyring.set_password(SERVICE, ACCOUNT, json.dumps(record))
        except Exception:
            raise CredentialStoreError("Local credential storage is unavailable") from None


def stored_subject() -> str | None:
    """Return who the saved credential belongs to, even if it has expired.

    Unknown or unreadable records return None, which callers treat as a change.
    """
    try:
        raw = keyring.get_password(SERVICE, ACCOUNT)
    except Exception:
        raise CredentialStoreError("Local credential storage is unavailable") from None
    try:
        subject = json.loads(raw)["subject"] if raw else None
    except (ValueError, TypeError, KeyError):
        return None
    return subject if isinstance(subject, str) and subject else None


def load_token() -> dict[str, Any] | None:
    """Load the token and reject expired credentials."""
    try:
        raw = keyring.get_password(SERVICE, ACCOUNT)
    except Exception:
        # Backends raise unrelated types whose text may include private detail.
        raise CredentialStoreError("Local credential storage is unavailable") from None

    if not raw:
        return None

    try:
        record = json.loads(raw)

        if not isinstance(record, dict):
            raise ValueError("Invalid credential structure")

        if time.time() >= float(record["expires_at"]) - 60:
            return None

        return record
    except (ValueError, TypeError, KeyError) as exc:
        raise CredentialStoreError(
            "Invalid locally stored LinkedIn credentials"
        ) from exc


def delete_token_if_current(access_token: str) -> None:
    """Remove the stored credential only if it still holds this token.

    Another sign-in process may have saved a newer one, which must be kept. The
    lock makes the comparison and the removal one step for this package.
    """
    with credential_lock():
        try:
            raw = keyring.get_password(SERVICE, ACCOUNT)
        except Exception:
            raise CredentialStoreError("Local credential storage is unavailable") from None
        try:
            current = json.loads(raw)["access_token"] if raw else None
        except (ValueError, TypeError, KeyError):
            return
        if current == access_token:
            delete_token()


def delete_token() -> None:
    """Remove the saved LinkedIn token from local storage."""
    with credential_lock():
        try:
            if keyring.get_password(SERVICE, ACCOUNT) is None:
                return
            keyring.delete_password(SERVICE, ACCOUNT)
        except keyring.errors.PasswordDeleteError:
            raise CredentialStoreError("The stored credential could not be removed") from None
        except Exception:
            raise CredentialStoreError("Local credential storage is unavailable") from None
