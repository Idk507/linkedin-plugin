"""Give the current gate status to the Codex session without secrets."""

import json
from pathlib import Path

STATUS = Path(__file__).resolve().parents[2] / "docs" / "STATUS.md"
LIMIT = 1500


def status_summary(text: str) -> str:
    """Put the first "Current gate" paragraph ahead of the truncated status."""
    paragraphs = text.split("\n\n")
    current = next((p for p in paragraphs if p.startswith("**Current gate")), "")
    return f"{current}\n\n{text}"[:LIMIT] if current else text[:LIMIT]


def main() -> int:
    """Emit a short context reminder from the repository status file."""
    snippet = (status_summary(STATUS.read_text(encoding="utf-8"))
               if STATUS.exists() else "No status file found.")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart", "additionalContext": (
            "Read AGENTS.md; live publishing remains disabled. Current status:\n" + snippet
        )
    }}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
