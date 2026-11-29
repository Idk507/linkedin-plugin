"""Best-effort Codex PreToolUse guard. Not an authorization mechanism."""

import json
import re
import sys
from typing import Any

# Rules about file content apply to shell commands and file patches alike.
CONTENT_RULES = (
    re.compile(r"LINKEDIN_LIVE_PUBLISH_ENABLED[\"']?\s*[=:]\s*[\"']?(?:true|1)\b", re.I),
    re.compile(r"^\*\*\* Delete File: .*(?:\.env|linkedin_drafts\.db)\s*$", re.I | re.M),
)
# Rules about running something apply only to shell commands.
SHELL_RULES = (
    re.compile(
        r"\b(?:curl|http|wget|irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\n]*"
        r"api\.linkedin\.com/(?:rest/posts|v2/ugcPosts)", re.I),
    re.compile(r"\b(?:rm|del|erase|ri|Remove-Item)\b[^\n]*(?:\.env|linkedin_drafts\.db)", re.I),
    # Approval decisions belong to the user, not to an assistant's shell.
    re.compile(r"(?:^|[;&|]\s*|\buv\s+run\b[^\n;&|]*\s)linkedin-mcp-approve\b", re.I | re.M),
    re.compile(r"\bpython[^\n;&|]*\s-m\s+linkedin_mcp\.approval_cli\b", re.I),
    re.compile(r"\bpython[^\n]*\s-c\s[^\n]*\bdecide_approval\s*\(", re.I),
)
SHELL_TOOLS = {"Bash", "exec_command", "shell", "PowerShell"}
PATCH_TOOLS = {"apply_patch", "Edit", "Write"}


def evaluate(payload: dict[str, Any]) -> str | None:
    """Return a reason for obvious dangerous tool calls, otherwise None.

    Hook inspection is inherently incomplete and must not replace runtime policy.
    """
    name = str(payload.get("tool_name", ""))
    args = payload.get("tool_input", payload.get("tool_args", {}))
    if not isinstance(args, dict):
        return None
    if name in SHELL_TOOLS:
        keys, rules = ("command", "cmd"), SHELL_RULES + CONTENT_RULES
    elif name in PATCH_TOOLS:
        keys, rules = ("command", "patch", "input", "content", "new_string"), CONTENT_RULES
    else:
        return None
    for key in keys:
        text = args.get(key, "")
        if isinstance(text, list):
            text = " ".join(str(part) for part in text)
        if isinstance(text, str) and any(rule.search(text) for rule in rules):
            return "High-risk action requires out-of-band human review; use approved service workflow."
    return None


def main() -> int:
    """Consume one JSON hook request and produce documented hook response."""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeError):
        print(json.dumps({"systemMessage": "Unparseable tool hook input; review manually."}))
        return 0
    reason = evaluate(payload if isinstance(payload, dict) else {})
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}))
    else:
        print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
