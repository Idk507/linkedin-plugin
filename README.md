# LinkedIn Personal MCP

A local MCP server (stdio) for Claude Code, Codex and other MCP clients. It reads your basic LinkedIn profile, manages post drafts on your machine and previews an offline approval.

**It cannot publish to LinkedIn.** It also cannot comment, react, send messages, search or read your feed. See [the compatibility plan](plans/CLIENT_COMPATIBILITY_PLAN.md) for what official APIs allow.

## Requirements

- [uv](https://docs.astral.sh/uv/) on your `PATH`
- Python 3.12 (uv can install it)
- For profile access: a LinkedIn developer app with "Sign In with LinkedIn using OpenID Connect"

From the repository folder:

```powershell
uv sync --frozen
```

## Connect a client

Replace `C:\path\to\linkedin_mcp` with your repository folder.

### Claude Code

Inside this repository, [.mcp.json](.mcp.json) registers the server. Start `claude` there and approve the `linkedin` server when asked.

To use it from any folder:

```powershell
claude mcp add --scope user linkedin -- uv run --frozen --no-dev --directory C:\path\to\linkedin_mcp linkedin-mcp
```

Check with:

```powershell
claude mcp list
```

### Codex

Inside this repository, [.codex/config.toml](.codex/config.toml) registers the server. Codex reads it only after you trust the project.

To use it from any folder (`codex.cmd` keeps PowerShell from dropping the `--`):

```powershell
codex.cmd mcp add linkedin -- uv run --frozen --no-dev --directory C:\path\to\linkedin_mcp linkedin-mcp
```

Check with:

```powershell
codex mcp list
```

Upgrade an old Codex CLI first. Version 0.92.0 lacks features that this repository's `.codex/` settings use.

### Claude Desktop and Cursor

These have not been tested with this server. Add this to `%APPDATA%\Claude\claude_desktop_config.json` (Claude Desktop) or `%USERPROFILE%\.cursor\mcp.json` (Cursor):

```json
{
  "mcpServers": {
    "linkedin": {
      "command": "uv",
      "args": ["run", "--frozen", "--no-dev", "--directory", "C:\\path\\to\\linkedin_mcp", "linkedin-mcp"]
    }
  }
}
```

If the app cannot find `uv`, use the full path shown by `(Get-Command uv).Source`.

### VS Code

Not tested. Add to `.vscode/mcp.json`:

```json
{
  "servers": {
    "linkedin": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "--frozen", "--no-dev", "--directory", "C:\\path\\to\\linkedin_mcp", "linkedin-mcp"]
    }
  }
}
```

## Settings

All local processes (server, sign-in, approval) read the same settings. Priority, highest first:

1. Process environment variables
2. The file named by `LINKEDIN_MCP_ENV_FILE`
3. `.env` in the data folder (`%USERPROFILE%\.linkedin-mcp\.env`)
4. `.env` in the repository folder

The server reads these files but keeps and uses only `LINKEDIN_DRAFT_DB` and `LINKEDIN_LOCAL_ACCOUNT_ID`. The sign-in app also reads the OAuth client settings. [.env.example](.env.example) lists them. Restart the process after a change.

`LINKEDIN_MCP_HOME` and `LINKEDIN_MCP_ENV_FILE` are read from the process environment only. All paths must be absolute.

## Where drafts are stored

By default: `%USERPROFILE%\.linkedin-mcp\linkedin_drafts.db`, whichever folder the client starts from.

### Upgrading from an earlier version

Before upgrading, stop every client and terminal still running the old server, and do not copy an old database into place while the new one is running. Otherwise drafts can end up split between two files.

Earlier versions stored the database in `data\linkedin_drafts.db` under the launch folder. If the server finds one in the repository or the launch folder, draft tools return `DATABASE_CHOICE_REQUIRED` and change nothing. Choose one, in `%USERPROFILE%\.linkedin-mcp\.env`:

- keep the old database: `LINKEDIN_DRAFT_DB=C:\path\to\linkedin_mcp\data\linkedin_drafts.db`
- start fresh: `LINKEDIN_DRAFT_DB=C:\Users\<you>\.linkedin-mcp\linkedin_drafts.db`

A database found elsewhere (another clone or folder) is not detected. Point `LINKEDIN_DRAFT_DB` at it to use it.

An old-format database then returns `MIGRATION_REQUIRED`. Stop every client using the server, then migrate with a new backup file. `local-single-user` is the default account name; use your `LINKEDIN_LOCAL_ACCOUNT_ID` if you set one. Read [docs/GATE_B.md](docs/GATE_B.md) first.

```powershell
uv run --frozen linkedin-mcp-migrate --database C:\path\to\linkedin_drafts.db --backup C:\path\to\linkedin_drafts.backup.db --legacy-account-id local-single-user
```

## Sign in to LinkedIn

1. Put `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` and `LINKEDIN_REDIRECT_URI` in one of the settings files. The redirect URI must match your LinkedIn app, for example `http://localhost:8000/auth/linkedin/callback`.
2. Run the sign-in command in your own terminal. It opens your browser, listens on this machine only, writes no access log and exits after sign-in.

   ```powershell
   uv run --frozen linkedin-mcp-auth connect
   ```

3. Approve on LinkedIn, using the same browser window. Add `--no-browser` to open the printed address yourself.

The redirect URI must be `http://localhost:<port>/auth/linkedin/callback` (or `127.0.0.1`). Sign-in needs the `openid` scope: LinkedIn's signed ID token is checked and the account ID it names is stored with the token in your operating system's credential store. Signing in as a different account expires open approval reviews. Sign in again when tools report that you are not connected. If you signed in with an earlier version, sign in once more so the account is recorded.

To remove the stored credential and expire open reviews:

```powershell
uv run --frozen linkedin-mcp-auth disconnect
```

## Use it

Ask your assistant, for example:

- "Check whether LinkedIn is connected."
- "Draft a LinkedIn post about my project and save it."
- "Show my drafts and shorten the latest one."

### Posting

Ask "Prepare that draft for posting". `prepare_linkedin_post` returns the exact saved text, length checks, warnings (such as hidden characters) and the steps to follow. You paste it into LinkedIn and publish it yourself. The server sends nothing, cannot tell whether you posted and keeps no record of it.

The server also offers two prompts, `connect_linkedin` and `draft_linkedin_post` (in Claude Code they appear as slash commands). A failed tool call reads `CODE: message. Next step: ...`.

Skills that guide assistants are in `.claude/skills`, `.agents/skills` and the optional [plugin](plugin/README.md).

### Offline approval preview

The approval tools exercise a local review flow and send nothing to LinkedIn. After the assistant requests approval, review the request in your own terminal within 15 minutes:

```powershell
uv run --frozen linkedin-mcp-approve <APPROVAL_ID>
```

Typing `APPROVE` approves it; any other answer rejects it, and closing the input decides nothing. If the ID starts with `-`, put `--` before it. The command requires an interactive terminal (PowerShell or Windows Terminal; Git Bash's default window may be refused) and shows hidden characters as `<U+XXXX>`. This is **not** authentication: a program running as you could still approve or change the database.

## Development

```powershell
uv run pytest -v
```

```powershell
uv run ruff check .
```

```powershell
uv run mypy src
```

Tests are offline. Project rules are in [AGENTS.md](AGENTS.md), current state in [docs/STATUS.md](docs/STATUS.md), gates in [plans/EXECUTION_PLAN.md](plans/EXECUTION_PLAN.md) and the long-form specification in [BUILD_WITH_CODEX.md](BUILD_WITH_CODEX.md).

## Publishing limits

An OpenID Connect `sub` is not treated as a LinkedIn Person URN until an authorized, documented method proves it. The `w_member_social` scope alone does not authorize `/v2/me`. Live publishing stays disabled until that is resolved, approvals are authenticated and single-use, and controlled acceptance tests pass. Browser automation is not an accepted workaround.
