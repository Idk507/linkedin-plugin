# Evidence-based current status

Updated: 2026-11-30. Review fixes after client compatibility Phases 1 to 4.

**Current gate:** Client compatibility Phases 1 to 4 are merged; follow-up review fixes implemented and stopped for review. Live-session acceptance and a real sign-in have not been observed. No publishing gate work started.

**Review fixes observed:** owner-only default storage on POSIX; backups published only when complete; reads create no database; `DATABASE_BUSY`; wider Markdown and invisible-character warnings; separate UTF-16 length flag; single-use sign-in under concurrent callbacks; second review expiry after an account change; redirect and scope validation; disconnect works with unreadable settings. A failed sign-in now removes only the credential it saved. Credential changes, the account-change sequence and disconnect now share a per-user file lock. Existing permissions change only in the built-in default folder. `uv run pytest`: **241 passed**; `ruff check .` and `mypy src` passed.

**Review fixes not verified:** POSIX permissions and hard-link backup on a real POSIX system (tests ran on Windows).

## Phase 4 record (merged)

**Phase 4 observed:** `linkedin-mcp-auth connect` and `disconnect`; browser-bound single-use state; host and redirect checks; ID token signature, issuer, audience and expiry checks with the subject stored; open reviews expire on account change or disconnect; review screen reveals hidden characters, refuses non-interactive input; first-run WAL retry (a 320-call reproduction went from 81 `database is locked` errors to 0). `uv run pytest`: **201 passed**; `ruff check .` and `mypy src` (21 files) passed. The real command served `/connect` on loopback with fake settings, rejected a forged callback and logged no code.

**Phase 4 not verified:** any real LinkedIn sign-in, real ID token or key endpoint, real OS credential store, browser cookie behaviour, or review in a real console.

**Still open:** a process running as the same user can read the token or edit the database; local review is not authenticated approval.

## Phase 3 record (merged)

**Phase 3 observed:** read-only `prepare_linkedin_post` returns exact draft text, integrity and length checks, warnings and manual steps (15 tools). `uv run pytest`: **154 passed**; `ruff check .` and `mypy src` (18 files) passed. A stdio session with a temporary database created a draft and prepared it. Tests show preparing makes no HTTP request or credential read, and the only HTTP write call in `src` is the OAuth token exchange.

**Phase 3 not verified:** live Claude Code or Codex conversations; LinkedIn's own character counting; how pasted text appears on LinkedIn. Recording a published post URL was not built.

## Phase 2 record

**Phase 2 observed:** server instructions and version; annotations, parameter descriptions and output schemas on all 14 tools; one error shape with next step; two prompts; usage skill and Claude Code skill copies; plugin manifests, marketplaces and hooks fixed; wider Codex guard. `uv run pytest`: **117 passed**; `ruff check .` and `mypy src` (17 files) passed. All three hook commands ran from a subfolder under cmd and Git Bash. Claude Code 2.1.332 with throwaway settings validated and installed the plugin (2 skills, 1 hook) and reported the server Connected.

**Phase 2 review fixes (PR 2):** shell-safe migration command with unused backup name; guard reads `cmd` and `patch` fields; stricter storage status and degraded health; schema violations use the shared error shape; published content limit; operation IDs. `uv run pytest`: **141 passed**; ruff and mypy passed. The client tooling checks above predate these fixes.

**Phase 2 not verified:** live Claude Code or Codex conversations (the plan's acceptance condition); hooks firing inside either assistant; Codex plugin install and any Codex later than 0.92.0; real settings, database, keyring, OAuth or LinkedIn calls.

## Phase 1 record (merged)


**Phase 1 observed:** `linkedin-mcp`, `linkedin-mcp-approve` and `linkedin-mcp-migrate` entry points; shared settings loading; default database in `~/.linkedin-mcp`; an existing launch-folder or checkout database now returns `DATABASE_CHOICE_REQUIRED` and is not touched; `.mcp.json` and `.codex/config.toml` register the server. `uv run pytest`: **83 passed**; `uv run ruff check .` passed (rules E4, E7, E9, F); `uv run mypy src` passed (14 files). On a fresh copy of the files with throwaway client settings: Claude Code 2.1.332 `mcp list` reported Connected using the project launch arguments at local scope, from the root and a subfolder; the project entry itself showed Pending approval. Codex CLI 0.92.0 listed the project and user entries; the same launch commands completed an SDK stdio handshake (14 tools).

**Phase 1 not verified:** live Claude Code or Codex conversations; approval of the project `.mcp.json` entry; Codex later than 0.92.0; Claude Desktop, Cursor, VS Code; real settings, database, keyring, OAuth or LinkedIn calls.

**Rollout still needed:** the owner must choose the database (see README) and, for a legacy schema, approve the backed-up migration.

## Gate B record (2026-11-03)

Gate A freshly inspected; see `docs/REPO_AUDIT.md`.

**Gate B implementation verified (review pending):** see `docs/GATE_B.md` and its acceptance plan. Added versioned explicit backed-up migration, local account namespaces, immutable revision/canonical approval snapshots and transactional local decisions/expiry. Final `uv run pytest -v`: **47 passed in 6.37s**, exit 0. Migration tested on temporary databases and a copy of the actual DB; original schema/rows unchanged. Original DB still needs explicit migration before upgraded draft/approval tools can use it. OAuth/profile/credential/author/capability modules remain byte-identical to the source backup; all 14 tool names retained. No live publishing path added. Local account namespaces are not verified OAuth identity; local CLI decisions are not authenticated write authorization.

**Gate A verified:** Python 3.12.12, installed MCP 2.3.0; server import and 14 registered tools; `uv run pytest -v` returned **22 passed in 2.55s** (exit 0). Workspace and bundle checks passed. Existing SQLite schema inspected read-only. Ruff/mypy not configured or run. OAuth/API integration and Inspector handshake were not repeated. Runtime behavior and configuration were not changed; no live publication was attempted. Project folder is untracked under the parent Downloads Git repository.

**Verified by user:** Python 3.12 + uv, MCP SDK 2.3.0; inspector connected; OAuth scopes `email,openid,profile,w_member_social`; `get_my_profile` retrieves identity; 8 capability/API tests passed at last explicit test log; SQLite draft created (revision 1); terminal approval APPROVED; offline `dry_run: true`, `ready_for_live_publish: false`; `/v2/me` returns HTTP 403.

**Not verified or absent:** live posts; authorized Person URN; true concurrency guarantees; account-scoped multiuser storage; remote ChatGPT connection; independently authenticated approval actor; durable one-time publication claim. Source tree and current full offline suite are now verified in the audit.

**Gate B position (2026-11-03):** B implemented and stopped for review; no C work started. Gate numbering follows `plans/EXECUTION_PLAN.md` (B storage/approval safety, C official API feasibility), resolving the blueprint numbering conflict for this work. Original DB rollout is pending explicit migration; no live publication is authorized.

**Instructions:** Update only after actual observation and tests. Never downgrade blockers based on assumption.
