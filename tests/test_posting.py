"""Assisted posting returns exact text and never writes to LinkedIn."""

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client

from linkedin_mcp import config, credential_store, drafts, posting, server
from linkedin_mcp.errors import WorkflowError

SOURCE = Path(__file__).resolve().parents[1] / "src" / "linkedin_mcp"


def call(tool: str, **arguments: Any):
    async def session() -> Any:
        async with Client(server.mcp) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(session())


@pytest.fixture
def no_external_access(monkeypatch):
    """Fail on any HTTP request or credential read."""

    def forbidden(*_: Any, **__: Any):
        pytest.fail("Assisted posting must not use HTTP or credentials")

    monkeypatch.setattr(httpx.Client, "send", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    monkeypatch.setattr(credential_store.keyring, "get_password", forbidden)


def test_prompt_to_ready_text_flow(no_external_access):
    """Draft, revise and prepare without contacting anything."""
    text = "Shipping it 🚀\n\nLine two (with [symbols] #tags @names)."
    draft = call("create_linkedin_draft", content="First version").structured_content
    call("update_linkedin_draft", draft_id=draft["id"], content=text, expected_revision=1)

    result = call("prepare_linkedin_post", draft_id=draft["id"])
    prepared = result.structured_content

    assert not result.is_error
    assert prepared["text"] == text
    assert prepared["published"] is False
    assert prepared["draft_revision"] == 2
    assert prepared["content_sha256"] == drafts.content_digest(text)
    assert prepared["character_count"] == len(text)
    assert prepared["utf16_length"] == len(text) + 1
    assert prepared["within_limit"] is True and prepared["warnings"] == []
    assert posting.FEED_URL in prepared["publish_steps"][0]
    assert "Not published" in prepared["message"]


def test_preparing_changes_nothing(no_external_access):
    draft = drafts.create_draft("Unchanged")

    posting.prepare_post(draft["id"])
    posting.prepare_post(draft["id"])

    assert drafts.get_draft(draft["id"]) == draft


@pytest.mark.parametrize("text,expected", [
    ("safe\u202etxt", "U+202E"),
    ("clear\x1b[2Jscreen", "U+001B"),
    ("zero\u200bwidth", "U+200B"),
])
def test_hidden_characters_are_reported(text, expected):
    prepared = posting.prepare_post(drafts.create_draft(text)["id"])

    assert prepared["text"] == text
    assert any(expected in warning for warning in prepared["warnings"])


def test_emoji_joiners_are_not_reported():
    family = "\U0001f469\u200d\U0001f4bb at work"

    assert posting.prepare_post(drafts.create_draft(family)["id"])["warnings"] == []


@pytest.mark.parametrize("text", ["**bold** claim", "# Heading\nbody"])
def test_markdown_is_reported(text):
    warnings = posting.prepare_post(drafts.create_draft(text)["id"])["warnings"]

    assert any("Markdown" in warning for warning in warnings)


def test_hashtags_are_not_markdown():
    assert posting.prepare_post(drafts.create_draft("#python rocks")["id"])["warnings"] == []


def test_double_counted_length_is_reported():
    prepared = posting.prepare_post(drafts.create_draft("\U0001f680" * 1600)["id"])

    assert prepared["within_limit"] is True
    assert prepared["utf16_length"] == 3200
    assert any("count twice" in warning for warning in prepared["warnings"])


def test_damaged_draft_is_refused():
    draft = drafts.create_draft("Original")
    with drafts.connect_db() as connection:
        connection.execute("UPDATE drafts SET content = 'Altered' WHERE id = ?", (draft["id"],))

    with pytest.raises(WorkflowError) as error:
        posting.prepare_post(draft["id"])

    assert error.value.code == "DRAFT_INTEGRITY_ERROR"
    assert "DRAFT_INTEGRITY_ERROR" in call("prepare_linkedin_post", draft_id=draft["id"]).content[0].text


def test_other_accounts_draft_is_not_prepared(monkeypatch):
    draft = drafts.create_draft("Private")
    monkeypatch.setenv("LINKEDIN_LOCAL_ACCOUNT_ID", "someone-else")

    result = call("prepare_linkedin_post", draft_id=draft["id"])

    assert result.is_error and "DRAFT_NOT_FOUND" in result.content[0].text
    assert "Private" not in result.content[0].text


def test_source_contains_no_linkedin_write():
    """The only HTTP write in the package is the OAuth token exchange."""
    writes: list[tuple[str, str]] = []
    for module in SOURCE.rglob("*.py"):
        source = module.read_text(encoding="utf-8")
        assert not re.search(r"rest/posts|ugcPosts|rest/images|rest/videos|socialActions", source), module
        for verb in re.findall(r"\bclient\.(post|put|patch|delete|request|send|stream)\(", source):
            writes.append((module.name, verb))

    assert writes == [("auth_web.py", "post")]
    assert config.source_checkout() is None  # the test suite stays isolated
