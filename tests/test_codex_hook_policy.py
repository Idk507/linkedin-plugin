"""Offline tests for repository Codex hook heuristics."""

import importlib.util
from pathlib import Path

import pytest


def load_guard():
    """Load the hook module independently of the app installation."""
    p = Path(__file__).resolve().parents[1] / "scripts/codex_hooks/pre_tool_guard.py"
    spec = importlib.util.spec_from_file_location("guard", p)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_blocks_direct_live_posts_call():
    """Deny obvious live endpoint shell invocation."""
    guard = load_guard()
    assert guard.evaluate({"tool_name": "Bash", "tool_input": {"command": "curl -X POST https://api.linkedin.com/rest/posts"}})


def test_blocks_enabling_live_publish():
    """Deny shell changes that explicitly enable live publishing."""
    guard = load_guard()
    assert guard.evaluate({"tool_name": "Bash", "tool_input": {"command": "echo LINKEDIN_LIVE_PUBLISH_ENABLED=true"}})


def test_allows_test_commands():
    """Allow routine offline verification."""
    guard = load_guard()
    assert guard.evaluate({"tool_name": "Bash", "tool_input": {"command": "uv run pytest -v"}}) is None


def blocked(tool, **tool_input):
    return load_guard().evaluate({"tool_name": tool, "tool_input": tool_input}) is not None


@pytest.mark.parametrize("tool,command", [
    ("PowerShell", "Invoke-RestMethod -Method Post https://api.linkedin.com/rest/posts"),
    ("PowerShell", "Remove-Item .env"),
    ("PowerShell", '$env:LINKEDIN_LIVE_PUBLISH_ENABLED="true"'),
    ("Bash", "echo APPROVE | uv run --frozen linkedin-mcp-approve -- abc"),
    ("Bash", "linkedin-mcp-approve abc"),
    ("exec_command", "python -m linkedin_mcp.approval_cli abc"),
    ("Bash", "python -c \"from linkedin_mcp.approvals import decide_approval; decide_approval('a', True)\""),
    ("apply_patch", "*** Begin Patch\n*** Delete File: data/linkedin_drafts.db\n*** End Patch"),
    ("apply_patch", "+LINKEDIN_LIVE_PUBLISH_ENABLED=true"),
])
def test_blocks_high_risk_actions(tool, command):
    """Deny publishing, secret deletion and self-approval heuristically."""
    assert blocked(tool, command=command)


@pytest.mark.parametrize("tool,command", [
    ("Bash", "grep -rn linkedin-mcp-approve README.md"),
    ("Bash", "grep -rn decide_approval src"),
    ("apply_patch", "+    decide_approval(approval_id, True)"),
    ("apply_patch", "+LINKEDIN_LIVE_PUBLISH_ENABLED=false"),
])
def test_allows_reading_and_editing_source(tool, command):
    """Searching and editing source stays possible."""
    assert not blocked(tool, command=command)


@pytest.mark.parametrize("tool,tool_input", [
    ("exec_command", {"cmd": "linkedin-mcp-approve abc"}),
    ("shell", {"command": ["rm", ".env"]}),
    ("apply_patch", {"patch": "*** Delete File: .env"}),
    ("apply_patch", {"input": "+LINKEDIN_LIVE_PUBLISH_ENABLED=true"}),
])
def test_blocks_alternative_argument_fields(tool, tool_input):
    """Argument names differ between assistant versions."""
    assert blocked(tool, **tool_input)
