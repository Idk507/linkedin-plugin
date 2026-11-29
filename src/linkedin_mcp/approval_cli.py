
"""Temporary local offline review CLI; not authenticated write authorization."""

import argparse
import json
import sys

from linkedin_mcp.approvals import (
    decide_approval,
    get_approval,
)
from linkedin_mcp.config import load_settings
from linkedin_mcp.textsafety import hidden_characters, visible


def _interactive() -> bool:
    """Require a person at a terminal; piped input cannot decide a review.

    This is defence in depth, not authentication.
    """
    return sys.stdin.isatty() and sys.stdout.isatty()


def _use_utf8() -> None:
    """Print emoji and other text regardless of the console's default encoding."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


def main() -> int:
    """Review and approve an exact LinkedIn draft snapshot."""
    _use_utf8()
    parser = argparse.ArgumentParser(
        description="Review a LinkedIn publishing request"
    )
    parser.add_argument(
        "approval_id",
        help="ID of the publishing approval request",
    )

    args = parser.parse_args()

    if not _interactive():
        print(
            "Refusing to review: run this yourself in an interactive terminal, such as "
            "PowerShell or Windows Terminal. Nothing was decided.",
            file=sys.stderr,
        )
        return 2

    try:
        load_settings()
        approval = get_approval(args.approval_id)

        if approval["status"] != "PENDING":
            print(f"Approval status: {approval['status']}")
            return 1

        print("\nLINKEDIN OFFLINE REVIEW (no live authorization)")
        print("=" * 60)
        print(f"Draft: {visible(approval['draft_id'])}")
        print(f"Revision: {approval['draft_revision']}")
        print(f"Expires: {approval['expires_at']}")
        print(f"SHA-256: {approval['content_hash']}")
        print(f"Local account: {visible(approval['account_id'])}")
        print(f"Payload SHA-256: {approval['payload_sha256']}")
        print("Author: UNVERIFIED | Target: LOCAL_OFFLINE")
        print("Visibility: PUBLIC | Distribution: MAIN_FEED")
        if not approval["canonical_payload"]:
            print("Legacy approval requires a new review request")
            return 1
        print("Exact canonical review payload:")
        print(visible(approval["canonical_payload"]))
        print("=" * 60)
        print(visible(approval["content_snapshot"]))
        print("=" * 60)
        hidden = hidden_characters(approval["content_snapshot"].replace("\r\n", "\n"))
        if hidden:
            print(
                "WARNING: the text contains hidden or direction-changing characters, "
                f"shown above as <U+XXXX>: {', '.join(hidden)}"
            )

        try:
            decision = input(
                "Approve this exact content? Type APPROVE: "
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nNo decision was recorded.", file=sys.stderr)
            return 1

        # Exact confirmation prevents accidental acceptance.
        approved = decision == "APPROVE"

        result = decide_approval(
            args.approval_id,
            approve=approved,
        )

        print(
            json.dumps(
                {
                    "approval_id": result["id"],
                    "status": result["status"],
                },
                indent=2,
            )
        )

        return 0 if approved else 1

    except (ValueError, OSError) as exc:
        print(f"Approval failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
