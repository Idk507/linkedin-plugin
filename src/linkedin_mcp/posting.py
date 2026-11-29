"""Assisted posting: hand the exact draft text to the user to publish by hand.

Nothing here contacts LinkedIn, drives a browser or records that a post exists.
"""

import unicodedata
from typing import Any

from linkedin_mcp.drafts import content_digest, get_draft
from linkedin_mcp.storage import WorkflowError

# The same limit drafts are saved under. LinkedIn's own counting is not verified.
CHARACTER_LIMIT = 3000
FEED_URL = "https://www.linkedin.com/feed/"
PUBLISH_STEPS = [
    f"Open {FEED_URL} and sign in.",
    "Choose to start a post.",
    "Paste the text.",
    "Check the text and the audience, then publish it yourself.",
]
# Joiners are format characters that ordinary emoji and several scripts need.
_ALLOWED_INVISIBLE = {"\n", "\t", "\r", "‌", "‍"}


def _warnings(text: str, utf16_length: int) -> list[str]:
    """Point out anything the user should look at before pasting."""
    found: list[str] = []
    hidden = sorted({
        f"U+{ord(character):04X}" for character in text
        if character not in _ALLOWED_INVISIBLE
        and unicodedata.category(character) in {"Cc", "Cf"}
    })
    if hidden:
        found.append(
            f"The text contains hidden or direction-changing characters ({', '.join(hidden)}). "
            "Remove them unless they are intended."
        )
    if utf16_length > CHARACTER_LIMIT:
        found.append(
            "Emoji or similar characters may count twice; LinkedIn could reject this length."
        )
    lines = text.splitlines()
    if "**" in text or any(line.startswith(("# ", "## ", "### ")) for line in lines):
        found.append("Markdown symbols are likely to appear literally in the post.")
    return found


def prepare_post(draft_id: str) -> dict[str, Any]:
    """Return one draft's exact text with length checks and manual posting steps."""
    draft = get_draft(draft_id)
    text: str = draft["content"]
    if content_digest(text) != draft["content_sha256"]:
        raise WorkflowError("DRAFT_INTEGRITY_ERROR", "Stored draft text failed its integrity check")
    utf16_length = len(text.encode("utf-16-le", errors="surrogatepass")) // 2
    return {
        "published": False,
        "draft_id": draft["id"],
        "draft_revision": draft["revision"],
        "content_sha256": draft["content_sha256"],
        "text": text,
        "character_count": len(text),
        "utf16_length": utf16_length,
        "character_limit": CHARACTER_LIMIT,
        "within_limit": len(text) <= CHARACTER_LIMIT,
        "warnings": _warnings(text, utf16_length),
        "publish_steps": list(PUBLISH_STEPS),
        "message": (
            "Not published. Show the user this text exactly and let them post it. "
            "Do not post it with a browser or any other tool."
        ),
    }
