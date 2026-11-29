"""The MCP contract assistants rely on, exercised through an in-memory client."""

import asyncio
import importlib.util
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from linkedin_mcp import (
    approvals,
    author_identity,
    capabilities,
    config,
    credential_store,
    guidance,
    server,
    tool_errors,
)
from linkedin_mcp.linkedin_client import LinkedInAPIError

EXPECTED = {
    # name: (read only, destructive, calls LinkedIn)
    "health_check": (True, None, False),
    "get_account_capabilities": (True, None, False),
    "get_linkedin_connection_status": (True, None, False),
    "get_my_profile": (True, None, True),
    "verify_linkedin_connection": (True, None, True),
    "check_linkedin_author_identity": (True, None, True),
    "create_linkedin_draft": (False, False, False),
    "get_linkedin_draft": (True, None, False),
    "list_linkedin_drafts": (True, None, False),
    "update_linkedin_draft": (False, True, False),
    "delete_linkedin_draft": (False, True, False),
    "request_publish_approval": (False, False, False),
    "get_publish_approval_status": (False, False, False),
    "preview_approved_publish": (False, False, False),
    "prepare_linkedin_post": (True, None, False),
}


@pytest.fixture(autouse=True)
def no_credentials(monkeypatch):
    """Contract tests never read the OS credential store."""
    monkeypatch.setattr(credential_store.keyring, "get_password", lambda *_: None)


def run(action):
    """Run one client session against the real server object."""

    async def session() -> Any:
        async with Client(server.mcp) as client:
            return await action(client)

    return asyncio.run(session())


def call(tool: str, **arguments: Any):
    return run(lambda client: client.call_tool(tool, arguments))


def failure(tool: str, **arguments: Any) -> str:
    result = call(tool, **arguments)
    assert result.is_error
    return result.content[0].text


def test_tool_metadata_is_complete():
    """Every tool is described, annotated and typed."""
    tools = run(lambda client: client.list_tools()).tools

    assert {tool.name for tool in tools} == set(EXPECTED)
    for tool in tools:
        read_only, destructive, remote = EXPECTED[tool.name]
        assert tool.description
        assert tool.output_schema and tool.output_schema.get("properties"), tool.name
        assert tool.annotations.title
        assert tool.annotations.read_only_hint is read_only, tool.name
        assert tool.annotations.destructive_hint is destructive, tool.name
        assert tool.annotations.open_world_hint is remote, tool.name
        for name, schema in tool.input_schema.get("properties", {}).items():
            assert schema.get("description"), f"{tool.name}.{name}"


def test_instructions_state_the_limits_first():
    """The truncated form of the instructions still warns about publishing."""
    assert "CANNOT publish" in server.mcp.instructions[:512]
    assert len(server.mcp.instructions) < 4096


def test_prompts_are_offered():
    prompts = run(lambda client: client.list_prompts()).prompts

    assert {prompt.name for prompt in prompts} == {"connect_linkedin", "draft_linkedin_post"}


def test_draft_and_review_flow():
    """Typed results carry the draft flow through to the user's review step."""
    assert call("list_linkedin_drafts").structured_content == {"drafts": [], "count": 0}
    draft = call("create_linkedin_draft", content="First").structured_content
    updated = call("update_linkedin_draft", draft_id=draft["id"], content="Second",
                   expected_revision=1).structured_content
    assert updated["revision"] == 2

    approval = call("request_publish_approval", draft_id=draft["id"]).structured_content
    assert approval["status"] == "PENDING"
    assert f"linkedin-mcp-approve -- {approval['id']}" in approval["next_step"]

    text = failure("preview_approved_publish", approval_id=approval["id"])
    assert "APPROVAL_REQUIRED" in text and approval["id"] in text

    approvals.decide_approval(approval["id"], True)
    preview = call("preview_approved_publish", approval_id=approval["id"]).structured_content
    assert preview["dry_run"] is True and preview["ready_for_live_publish"] is False
    assert call("delete_linkedin_draft", draft_id=draft["id"]).structured_content["deleted"]


@pytest.mark.parametrize("tool,arguments,code", [
    ("get_linkedin_draft", {"draft_id": "missing"}, "DRAFT_NOT_FOUND"),
    ("delete_linkedin_draft", {"draft_id": "missing"}, "DRAFT_NOT_FOUND"),
    ("get_publish_approval_status", {"approval_id": "missing"}, "APPROVAL_NOT_FOUND"),
    ("create_linkedin_draft", {"content": "x" * 3001}, "INVALID_CONTENT"),
    ("get_my_profile", {}, "NOT_CONNECTED"),
])
def test_errors_have_code_and_next_step(tool, arguments, code):
    text = failure(tool, **arguments)

    assert f"{code}: " in text
    assert "Next step: " in text


def test_limit_is_validated_by_schema():
    assert "limit" in failure("list_linkedin_drafts", limit=1000)


@pytest.mark.parametrize("tool", [
    "get_account_capabilities", "get_linkedin_connection_status", "get_my_profile",
])
def test_credential_store_failure_is_safe(monkeypatch, tool):
    """Backend error text never reaches the client."""

    def broken(*_):
        raise OSError("private backend detail")

    monkeypatch.setattr(credential_store.keyring, "get_password", broken)
    text = failure(tool)

    assert "CREDENTIAL_UNAVAILABLE" in text
    assert "private backend detail" not in text


@pytest.mark.parametrize("tool,arguments", [
    ("list_linkedin_drafts", {}),
    ("create_linkedin_draft", {"content": "x"}),
    ("get_linkedin_draft", {"draft_id": "x"}),
])
def test_unreadable_database_is_reported(tool, arguments):
    """A corrupt file yields a stable code without raw database text."""
    (config.data_home() / config.DATABASE_NAME).write_bytes(b"not a database" * 100)

    text = failure(tool, **arguments)

    assert "STORAGE_ERROR" in text and "file is not a database" not in text
    assert call("health_check").structured_content["database_state"] == "unreadable"


def test_legacy_database_gives_owner_the_migration_command():
    path = config.data_home() / config.DATABASE_NAME
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE drafts (id TEXT)")
    connection.close()

    text = failure("list_linkedin_drafts")
    health = call("health_check").structured_content

    assert "MIGRATION_REQUIRED" in text and "linkedin-mcp-migrate" in text
    assert health["database_state"] == "migration_required"
    draft = call("get_account_capabilities").structured_content["capabilities"]["draft_local"]
    assert draft["available"] is False


def test_health_check_creates_nothing():
    result = call("health_check").structured_content

    assert result["database_state"] == "not_created"
    assert result["publishing"] == "not_available"
    assert not (config.data_home() / config.DATABASE_NAME).exists()


def test_capabilities_report_local_drafts(monkeypatch):
    monkeypatch.setattr(capabilities, "load_token", lambda: None)

    result = call("get_account_capabilities").structured_content["capabilities"]

    assert result["draft_local"]["available"] is True
    assert result["post_publish"]["available"] is False
    assert "sign in" in result["profile_read"]["reason"]


def test_profile_and_identity_match_their_schemas(monkeypatch):
    """Optional and nullable fields survive output validation."""
    profile = {"id": "sample", "name": "Sample", "given_name": None,
               "family_name": None, "email": None, "picture": None}
    monkeypatch.setattr(server, "fetch_linkedin_profile", lambda: profile)

    assert call("get_my_profile").structured_content == profile
    assert call("verify_linkedin_connection").structured_content["verified"] is True
    status = call("get_linkedin_connection_status").structured_content
    assert status["connected"] is False and status["next_step"]
    monkeypatch.setattr(author_identity, "load_token", lambda: None)
    assert call("check_linkedin_author_identity").structured_content["available"] is False


def test_skill_copies_match():
    """Each assistant reads the same skill text."""
    path = Path(__file__).resolve().parents[1] / "scripts" / "sync_skills.py"
    spec = importlib.util.spec_from_file_location("sync_skills", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    for source, copy in module.copies():
        assert copy.read_bytes() == source.read_bytes(), copy


@pytest.mark.parametrize("tool,arguments,code", [
    ("list_linkedin_drafts", {"limit": 1000}, "INVALID_LIMIT"),
    ("create_linkedin_draft", {"content": "   "}, "INVALID_CONTENT"),
    ("get_linkedin_draft", {}, "INVALID_ARGUMENT"),
    ("update_linkedin_draft", {"draft_id": "x", "content": "y", "expected_revision": 0},
     "INVALID_ARGUMENT"),
])
def test_schema_violations_use_the_same_error_shape(tool, arguments, code):
    text = failure(tool, **arguments)

    assert text.startswith(f"{code}: ")
    assert "Next step: " in text and "[operation " in text


def test_rejected_values_are_not_echoed():
    text = failure("create_linkedin_draft", content="private-marker " * 300)

    assert "private-marker" not in text


def test_content_limit_is_published_and_applies_after_trimming():
    tools = run(lambda client: client.list_tools()).tools
    schema = next(t for t in tools if t.name == "create_linkedin_draft").input_schema

    assert schema["properties"]["content"]["maxLength"] == 3000
    padded = call("create_linkedin_draft", content="  " + "x" * 3000 + "  ")
    assert len(padded.structured_content["content"]) == 3000


def test_operation_id_links_message_and_log(caplog):
    text = failure("get_linkedin_draft", draft_id="missing")

    operation = text.rsplit("[operation ", 1)[1].rstrip("]")
    assert f"operation={operation} tool=get_linkedin_draft code=DRAFT_NOT_FOUND" in caplog.text


def test_every_workflow_code_has_a_next_step():
    source = Path(__file__).resolve().parents[1] / "src" / "linkedin_mcp"
    codes: set[str] = set()
    for module in source.glob("*.py"):
        text = module.read_text(encoding="utf-8")
        for match in re.finditer(r"WorkflowError\(", text):
            window = text[match.end():match.end() + 200].split("\n\n")[0]
            codes.update(re.findall(r"""['"]([A-Z]+(?:_[A-Z]+)+)['"]""", window))

    assert {"DATABASE_CHOICE_REQUIRED", "SCHEMA_UNSUPPORTED"} <= codes
    # These two are built from the current state or request.
    dynamic = {"MIGRATION_REQUIRED", "APPROVAL_REQUIRED"}
    assert not codes - set(tool_errors.NEXT_STEPS) - dynamic


def test_incomplete_schema_is_not_ready():
    connection = sqlite3.connect(config.data_home() / config.DATABASE_NAME)
    connection.execute("CREATE TABLE schema_migrations (version INTEGER)")
    connection.execute("INSERT INTO schema_migrations VALUES (1)")
    connection.commit()
    connection.close()

    health = call("health_check").structured_content

    assert health["database_state"] == "unsupported_schema"
    assert health["status"] == "degraded"


def test_directory_as_database_is_unreadable():
    (config.data_home() / config.DATABASE_NAME).mkdir()

    health = call("health_check").structured_content

    assert health["database_state"] == "unreadable" and health["status"] == "degraded"


@pytest.mark.parametrize("code", ["UPSTREAM_FORBIDDEN", "RATE_LIMITED", "LINKEDIN_REQUEST_FAILED"])
def test_verification_failures_include_a_next_step(monkeypatch, code):
    def fail():
        raise LinkedInAPIError("failed", code=code)

    monkeypatch.setattr(server, "fetch_linkedin_profile", fail)
    result = call("verify_linkedin_connection").structured_content

    assert result["verified"] is False and result["next_step"]


@pytest.mark.parametrize("value", [
    'a"; Remove-Item x; "', "a$(whoami)", "a`n", "a\nb", "a”; calc", "trailing\\",
])
def test_migration_command_never_embeds_unsafe_values(value):
    step = guidance.migration_step(value, value)

    # A derived backup name may be safe even when the raw value is not.
    assert f'"{value}"' not in step
    assert '--database "<database path>"' in step
    assert '--legacy-account-id "<account ID>"' in step


def test_migration_command_keeps_ordinary_values_and_unused_backup(tmp_path):
    database = tmp_path / "My Drafts (old).db"
    Path(f"{database}.backup").write_bytes(b"earlier attempt")

    step = guidance.migration_step(str(database), "local-single-user")

    assert f'--database "{database}"' in step
    assert f'--backup "{database}.backup2"' in step

