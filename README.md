# mcp-lock

Lock the tool definitions of your MCP servers. Catch changes in CI.

An MCP server can change its tool names, descriptions or schemas at any time. The agent reads the new text and follows it. Nobody reviews the change.

mcp-lock records each tool in `mcp.lock.json`. When a tool changes, `mcp-lock check` fails and shows the diff.
