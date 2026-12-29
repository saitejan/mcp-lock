# Changelog

## 0.3.1 (2026-12-29)

- Write the lockfile with LF line endings on every OS. Before, a lockfile written on Windows had CRLF line endings.
- Support Python 3.14. CI now tests on Python 3.14 and on Windows.

## 0.3.0 (2026-12-17)

- Add the `mcp-lock-check` hook for pre-commit.

## 0.2.0 (2026-12-14)

- Fetch tools from streamable HTTP servers. The config can give static headers.
- Skip servers that need OAuth. `lock` and `check` show a warning. `--strict` does not fail for them.
- Show a 401 from a server with an `Authorization` header as an error.
- Replace a password in a server URL and secret URL query values with `<redacted>` in the lockfile.
- Replace header values and the expanded URL with `<redacted>` in error messages.
- `check` connects once to a new HTTP server to see if it needs OAuth.
- `lock` shows the lockfile path relative to the current directory.
- Add a demo server in `demo/`.

## 0.1.0 (2026-12-11)

First release on PyPI as `mcp-lockfile`. The command is `mcp-lock`.

- Read `.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json` and `claude_desktop_config.json`. Expand `${VAR}` references.
- Fetch tools from stdio servers, with a timeout and pagination.
- `lock` writes `mcp.lock.json` with the start command and a SHA-256 hash for each tool. `--only NAME` updates only those servers.
- `check` compares the live servers with the lockfile. It exits with 0 (no change), 1 (change found) or 2 (error). Use `--json` for JSON output and `--strict` to fail when a server cannot be reached.
- Show hints for hidden characters, suspicious text and the same tool name on more than one server.
- Replace secret-like arguments with `<redacted>` in the lockfile.
- Keep server stderr and show the last 20 lines on failure. `--verbose` shows all lines.
