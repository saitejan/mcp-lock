# mcp-lock

Lock the tool definitions of your MCP servers. Catch changes in CI.

An MCP server can change its tool names, descriptions or schemas at any time. The agent reads the new text and follows it. Nobody reviews the change.

mcp-lock records each tool in `mcp.lock.json`. When a tool changes, `mcp-lock check` fails and shows the diff.

mcp-lock supports stdio servers only.

## Quick start

Install the `mcp-lockfile` package with `uv` or `pipx`. It gives you the `mcp-lock` command.

```sh
uv tool install mcp-lockfile
# or
pipx install mcp-lockfile
```

Go to your project. Lock the servers and commit the lockfile:

```sh
mcp-lock lock
git add mcp.lock.json
git commit -m "lock mcp tools"
```

Run `check` in CI or before you start your agent:

```sh
mcp-lock check
```

`check` exits with code 1 if a tool changed. Read the diff. If the change is safe, run `mcp-lock lock` again and commit the new lockfile.

## Risks

- `lock` and `check` start each server in the config. This runs the server code on your machine or CI runner. Use `--only NAME` to start only the servers you trust.
- A server can see the environment variables that the config gives it. Do not run `check` with secrets that the server must not have.
- mcp-lock finds changes. It does not tell you if a tool is safe. Read each diff before you lock it again.

## Usage

Run `lock` in the directory that has your MCP config:

```sh
mcp-lock lock
```

mcp-lock looks for `.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json` or `claude_desktop_config.json`. Use `--config PATH` to give a different file.

mcp-lock looks only in the current directory. To lock Claude Desktop, give the path of its config:

| OS | Path |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |

```sh
mcp-lock lock --config ~/Library/Application\ Support/Claude/claude_desktop_config.json
```

`lock` writes `mcp.lock.json` next to the config. Commit this file.

**Warning:** `lock` starts each server in the config. This runs the server code on your machine. Use `--only NAME` to lock only the servers you trust.

The lockfile keeps the start command, the arguments and the names of the environment variables. It never keeps environment values. It keeps `${VAR}` references as they are in the config.

Some arguments look like secrets. Examples are the value after `--token` or `--api-key`, a known token format such as `ghp_...`, or a long random string. The lockfile keeps `<redacted>` in place of such a value. `check` does not see a change to the value. `lock` shows a hint for these arguments. Move the value to an environment variable and use `${VAR}` in the config.

For each tool, the lockfile keeps the name, description, input schema, annotations and a SHA-256 hash.

`lock --only NAME` updates only those servers. The other servers in the lockfile stay the same.

### Check for changes

Run `check` to compare the live servers with `mcp.lock.json`:

```sh
mcp-lock check
```

`check` also starts each server in the config. The warning above applies.

`check` shows the added, removed and changed tools for each server:

```text
demo: changed
  + ping
  ~ add
    inputSchema.required
  ~ echo
      --- locked
      +++ live
      @@ -1 +1 @@
      -Echo the text.
      +Echo the text back.
```

A changed description shows as a unified diff. A changed schema or annotation shows as a list of JSON paths. A changed start command shows the names of the changed fields, not their values.

`check` does not start a server that is not in the lockfile. It reports the server as new. Run `mcp-lock lock --only NAME` to add it.

If a server cannot start or does not answer, `check` shows a warning and continues. Use `--strict` to fail in this case.

### Server output

mcp-lock keeps the stderr output of each server. If a server fails, `lock` and `check` show the last 20 lines under the error. `check --json` puts these lines in the `stderr` field.

Use `--verbose` to show all stderr lines of each server, also when the server works. mcp-lock shows each line when the server writes it. Each line starts with the server name.

mcp-lock replaces the values of the server's environment variables with `<redacted>` in this output.

Use `--json` to get the result as JSON.

`check` exits with one of these codes:

| Code | Meaning |
|---|---|
| 0 | No change |
| 1 | Change found |
| 2 | Error, or a server cannot be reached with `--strict` |

### Hints

mcp-lock shows hints for tools that look risky. A hint is a warning. It does not change the exit code.

mcp-lock looks for:

- Hidden characters: zero-width characters, bidi controls, Unicode tag characters and terminal control characters.
- Suspicious text: "ignore previous", "do not tell the user", `~/.ssh`, `.env` and "credentials".
- A tool that names a tool from a different server.
- The same tool name on more than one server.

mcp-lock looks in the name, the description, the input schema and the annotations of each tool.

`lock` shows hints for all tools. `check` shows hints only for added and changed tools. Both commands show the same tool name on more than one server every time.

```text
hint: tool 'search' is on more than one server: docs, web
hint: web/search: hidden character U+200B in description
```

With `--json`, the hints are in the `hints` list.
