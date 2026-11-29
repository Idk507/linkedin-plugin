"""Real stdio sessions against the server launched from unrelated folders.

Only local draft tools are called, so no credential store or network is used.
The package is copied aside so a developer's checkout settings and database
cannot influence the subprocess.
"""

import asyncio
import json
import os
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def server_environment(tmp_path):
    """Describe an installed copy of the package with an empty data folder."""
    install = tmp_path / "install"
    shutil.copytree(ROOT / "src" / "linkedin_mcp", install / "linkedin_mcp",
                    ignore=shutil.ignore_patterns("__pycache__"))
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("LINKEDIN_")}
    environment["PYTHONPATH"] = str(install)
    environment["LINKEDIN_MCP_HOME"] = str(tmp_path / "home")
    return environment


def call(environment: dict[str, str], folder: Path, tool: str | None = None,
         arguments: dict[str, Any] | None = None) -> Any:
    """Run one session: list the tools, or call a single tool."""
    folder.mkdir(exist_ok=True)

    async def session_call() -> Any:
        parameters = StdioServerParameters(
            command=sys.executable, args=["-m", "linkedin_mcp"],
            env=environment, cwd=folder,
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                if tool is None:
                    return await session.list_tools()
                return await session.call_tool(tool, arguments or {})

    return asyncio.run(asyncio.wait_for(session_call(), timeout=60))


def test_handshake_lists_all_tools(server_environment, tmp_path):
    """The module entry point serves MCP from a folder outside the project."""
    listed = call(server_environment, tmp_path / "elsewhere")

    names = {tool.name for tool in listed.tools}
    assert len(names) == 14
    assert {"health_check", "create_linkedin_draft", "preview_approved_publish"} <= names


def test_draft_is_visible_from_another_folder(server_environment, tmp_path):
    """Two server processes in different folders share one database."""
    created = call(server_environment, tmp_path / "first",
                   "create_linkedin_draft", {"content": "Across folders"})
    draft_id = json.loads(created.content[0].text)["id"]

    found = call(server_environment, tmp_path / "second",
                 "get_linkedin_draft", {"draft_id": draft_id})

    assert json.loads(found.content[0].text)["content"] == "Across folders"
    assert (tmp_path / "home" / "linkedin_drafts.db").is_file()


def test_database_choice_reaches_the_client(server_environment, tmp_path):
    """Listing drafts explains a pending database choice."""
    folder = tmp_path / "old-project"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "linkedin_drafts.db").write_bytes(b"existing")

    result = call(server_environment, folder, "list_linkedin_drafts")

    assert result.is_error
    assert "DATABASE_CHOICE_REQUIRED" in result.content[0].text


def test_client_registrations_use_declared_entry_point():
    """Committed client configurations launch a script the project declares."""
    with (ROOT / "pyproject.toml").open("rb") as stream:
        scripts = tomllib.load(stream)["project"]["scripts"]
    claude = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    with (ROOT / ".codex" / "config.toml").open("rb") as stream:
        codex = tomllib.load(stream)

    for server in (claude["mcpServers"]["linkedin"], codex["mcp_servers"]["linkedin"]):
        assert server["command"] == "uv"
        assert server["args"][-1] in scripts
