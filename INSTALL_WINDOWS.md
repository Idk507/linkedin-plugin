# Windows installation

1. Install uv, then open a new PowerShell window:

   ```powershell
   winget install --id astral-sh.uv -e
   ```

2. In the repository folder, install the locked dependencies:

   ```powershell
   uv sync --frozen
   ```

3. Create the data folder for settings and drafts:

   ```powershell
   New-Item -ItemType Directory -Force "$env:USERPROFILE\.linkedin-mcp"
   ```

4. Follow [README.md](README.md) to connect Claude Code, Codex or another client, and to sign in to LinkedIn.

If you used an earlier version, read "Upgrading from an earlier version" in the README before using draft tools. Never commit `.env` files or databases.

Project-scoped `.codex/config.toml` and `.codex/hooks.json` load only in trusted Codex projects. Hooks are advisory checks, not a security boundary.
