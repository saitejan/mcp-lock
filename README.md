# mcp-lock

Lock the tool definitions of your MCP servers. Catch changes in CI.

An MCP server can change its tool names, descriptions or schemas at any time. The agent reads the new text and follows it. Nobody reviews the change.

mcp-lock records each tool in `mcp.lock.json`. When a tool changes, `mcp-lock check` fails and shows the diff.

## Usage

Run `lock` in the directory that has your MCP config:

```sh
mcp-lock lock
```

mcp-lock looks for `.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json` or `claude_desktop_config.json`. Use `--config PATH` to give a different file.

`lock` writes `mcp.lock.json` next to the config. Commit this file.

**Warning:** `lock` starts each server in the config. This runs the server code on your machine. Use `--only NAME` to lock only the servers you trust.

The lockfile keeps the start command, the arguments and the names of the environment variables. It never keeps environment values. It keeps `${VAR}` references as they are in the config.

For each tool, the lockfile keeps the name, description, input schema, annotations and a SHA-256 hash.

`lock --only NAME` updates only those servers. The other servers in the lockfile stay the same.

mcp-lock supports stdio servers only.
