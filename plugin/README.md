# Optional plugin

Skills that teach an assistant to use (`linkedin-usage`) and set up (`linkedin-mcp-onboarding`) the LinkedIn MCP server, plus a passive session reminder hook.

The plugin does **not** register or start the server. The server runs from your local checkout with your private settings, so register it as described in the [repository README](../README.md).

Claude Code, from the repository folder:

```powershell
claude plugin marketplace add .
```

```powershell
claude plugin install linkedin-mcp-engineering@linkedin-mcp
```

Codex reads the marketplace in `.agents/plugins/marketplace.json`; install steps depend on your Codex version and have not been tested.

Manifests: `.claude-plugin/plugin.json` (Claude Code), `plugin.json` (portable) and `.codex-plugin/plugin.json` (older Codex). Review hook commands before trusting them. Edit `skills/linkedin-usage/SKILL.md` here, then run `uv run python scripts/sync_skills.py`.
