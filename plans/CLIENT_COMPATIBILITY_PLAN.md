# Plan: make the LinkedIn MCP usable from Claude Code, Codex and other assistants

Status: **Phases 1 to 3 merged; Phase 4 implemented, awaiting review and a real sign-in** (evidence in `docs/STATUS.md`). Live-session acceptance for Phases 2 and 3 is unconfirmed. API publishing not started. Section 2 describes the state before Phase 1.
Date: 2026-11-29. Follows `AGENTS.md`: one phase at a time, stop for review after each.

## 1. Goal and honest scope

Goal: a user types a prompt and the assistant does the LinkedIn work.

Official APIs allow only part of that. Scraping, browser-automated publishing and internal APIs stay excluded.

| Request | Possible by permitted means? |
|---|---|
| View own basic profile | Yes, works today |
| Draft, revise, list, delete drafts | Yes, works today (once connected and the database is migrated) |
| Prepare a post that the user publishes by hand | Yes, can be built now (Phase 3) |
| Publish text, link, image, video through the API | Self-serve scope exists. Blocked here by the author ID and terms questions (section 6) |
| Edit or delete own post, multi-image, document, poll | Scope listed; access for a self-serve app unconfirmed |
| Comment, react, own post analytics, company pages | Needs LinkedIn approval, generally for a registered organization |
| Messages, invitations, connections list, others' profiles, profile editing | Partner or restricted programs only |
| Home feed, people or job search, job applications | No permitted API found |
| Unattended or bulk engagement | Prohibited |

LinkedIn [API Terms](https://www.linkedin.com/legal/l/api-terms-of-use) 3.1(26) prohibits using the APIs to automate posting. No carve-out was found in that section. This plan treats per-post human action as mandatory. Whether agent-assisted API posting is allowed is a question for LinkedIn.

## 2. Findings that drive the plan

Evidence: "run" means a subagent reproduced it on temporary data; "read" means confirmed in source.

### Cannot install or connect
1. No client registration: no `.mcp.json`, no `[mcp_servers]` in `.codex/config.toml`, no documented run command. (read)
2. No console entry point; `uvx` and `uv tool install` fail. (run; `pyproject.toml` read)
3. Launching from outside the repo fails with `ModuleNotFoundError`. (run)
4. Database path is relative to the launch folder, so each folder gets its own drafts and approvals. (run; `storage.py:37`)
5. A legacy database returns `MIGRATION_REQUIRED` until migrated; `docs/STATUS.md` says the real one has not been. (run on a synthetic database; real one not opened)

### Connects, but an assistant cannot use it well
6. No server instructions, version or prompts; no tool annotations or parameter descriptions. (run)
7. Inconsistent errors: some return `success:false`, others an opaque failure that loses the reason. (run)
8. Capability manifest says draft storage is not implemented. It is. (run; `capabilities.py`)
9. Sign-in and approval are undiscoverable: no tool or message gives the next command. (run)
10. `.env` is loaded by the sign-in app only, so the three processes can disagree on settings. (run)

### Harness files
11. Plugin hook uses `${PLUGIN_ROOT}`; Claude Code provides `${CLAUDE_PLUGIN_ROOT}`. (simulated)
12. No `.claude-plugin/plugin.json` or marketplace; no skill that teaches an assistant to use the server. (read, run)
13. Codex hooks fail when started from a subfolder; the guard misses PowerShell and file edits; the injected status is truncated before "Current gate". (run)
14. Installed Codex CLI is 0.92.0 (latest seen: 0.172.0) and lacks the hooks and multi-agent features the config sets. (run)

### Safety and correctness
15. The agent can approve its own request by piping `APPROVE`, importing `decide_approval`, or writing SQL. (run; read)
16. A shell-capable agent running as the same user can read the stored token and call LinkedIn directly. (traced, not executed)
17. Credentials are not bound to an account identity; switching accounts keeps old approvals valid. (read)
18. Sign-in: a wrong `state` cancels the pending one; the default server log would record the code; default scopes lack `w_member_social`. (run and read; logging from source only)
19. Review screen prints raw control characters, so draft text could disguise what is being approved. (run)
20. Schema forbids marking an approval consumed or claimed, so publishing needs a v2 migration. (run; read)
21. A fresh `uv run pytest` can pick up a global install; ruff and mypy are undeclared. (run)

Baseline: 66 tests pass in a synced environment (`docs/STATUS.md` says 47). `mypy src` passes. `ruff check` reports 2 unused imports. Nothing in `src/` can publish.

## 3. Phase 1: install and connect

| Change | Files |
|---|---|
| Entry points `linkedin-mcp`, `linkedin-mcp-migrate`, `linkedin-mcp-approve`; `main()` | `pyproject.toml`, `server.py`, `__main__.py` |
| One config module: absolute per-user data folder, shared env loading, existing overrides kept | new `config.py`, `storage.py`, `auth_web.py` |
| Client registration | `.mcp.json`, `.codex/config.toml` |
| Setup guide for Claude Code, Codex, Claude Desktop, Cursor, VS Code, including sign-in with access logging off | `README.md`, `INSTALL_WINDOWS.md`, `.env.example` |
| Dev dependency group; stop tracking egg-info | `pyproject.toml`, `.gitignore` |

Data rule: if a repo-local `data/` database exists, report it and require an explicit choice. Never move, overwrite or migrate it silently.

Accept when:
- from a fresh clone, Claude Code and Codex both list the server as connected;
- a draft created from one folder is readable from another;
- an stdio handshake test run from an unrelated folder passes;
- `uv run pytest -v`, `ruff check` and `mypy src` pass.

Rollback: revert the branch. No database is touched.

## 4. Phase 2: tool contract and usage guidance

- Server instructions covering setup, the draft flow and "this server cannot publish".
- Annotations, parameter descriptions and limits, typed results. Keep all 14 tool names.
- One error shape: stable code, readable message, `next_step`. Map keyring and SQLite errors.
- Fix capability manifest and `health_check` phase; report data path and setup state.
- Prompts for connecting and drafting.
- Usage skill for assistants; fix plugin manifests and hooks; add marketplace files; make repo skills visible to Claude Code; fix Codex hook paths and guard coverage.
- Decide whether `get_my_profile` should keep returning the email address.

Accept when: contract tests cover schemas, annotations and errors, and a live session in each of Claude Code and Codex completes "check my setup, draft a post, revise it" from plain prompts.

## 5. Phase 3: assisted posting (first end-to-end result)

- New read-only tool returning the exact final text of a draft, with length checks and instructions to paste it into LinkedIn.
- The user publishes by hand. Optionally record the post URL, labelled as user-reported.
- The server never claims it published, and makes no LinkedIn write call.

This needs no author ID, no publish scope and no browser automation.

Accept when: prompt to ready-to-paste text works in both clients, and tests show no LinkedIn write request exists.

## 6. Phase 4: sign-in and local safety fixes

Requires the `linkedin-publishing-safety` workflow.

- `linkedin-mcp-auth` command, loopback only, access log off, disconnect support.
- Fix state handling, browser binding and missing-expiry handling.
- Validate the ID token, store the subject, invalidate approvals when the account changes.
- Sanitize the review screen, handle UTF-8, require an interactive terminal (defence in depth only).
- Fix concurrent first-run database locking.

## 7. API publishing: blocked until the owner resolves three things

1. **Author ID.** The [Share on LinkedIn](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin) page points to the [sign-in page](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/sign-in-with-linkedin-v2) for the Person URN, but that page never says `sub` is it. `/v2/me` returns 403. `AGENTS.md` forbids guessing. Action: ask LinkedIn developer support in writing.
2. **Terms.** Ask in the same request whether a post that a member approves individually, prepared by an AI assistant, is permitted.
3. **Trust boundary.** Choose one:
   - Recommended: token, database and publisher run under a separate OS account or host; the assistant reaches only MCP tools; approval needs a human-only factor such as Windows Hello.
   - Weaker: same OS user with a human-only approval factor. It guards the tool path, but a shell-capable agent could still read the token (finding 16). Whether this satisfies `AGENTS.md` is the owner's call.

Then, following `plans/EXECUTION_PLAN.md`:

| Gate | Work |
|---|---|
| C | Record the author evidence; resolver stays fail-closed |
| D | Posts adapter with fake transport, version header (202611 current; 202601 sunsets 2027-01-15), text escaping, error mapping |
| E | Schema v2: author binding, one-time claim, audit, unknown-outcome state, no automatic retry |
| F | Authenticated human approval and revocation |
| G | One human-run live test, `LINKEDIN_LIVE_PUBLISH_ENABLED` off by default |
| I | Media, edit, delete; other features only with approved access |

Remote use (ChatGPT, claude.ai) is Gate H and out of scope here.

## 8. Needed from the owner

| When | Item |
|---|---|
| Phase 1 | Approve the data-folder change; upgrade Codex CLI |
| Phase 2 | Approve migrating the real database with a backup |
| Before Gate C | Contact LinkedIn; choose the trust boundary |

## 9. Not verified

- No live Claude Code or Codex model session, no Codex 0.172, Claude Desktop, Cursor or VS Code test.
- No real `.env`, database, keyring, OAuth exchange or LinkedIn API call.
- LinkedIn capability rows come from documentation, not testing.
