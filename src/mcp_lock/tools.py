import sys
import tempfile
from collections import deque

import anyio
from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_lock.config import Server

DEFAULT_TIMEOUT = 20.0
STDERR_LINES = 20


class FetchError(Exception):
    def __init__(self, message: str, stderr: list[str] | None = None):
        super().__init__(message)
        self.stderr = stderr or []


def fetch_tools(
    server: Server, timeout: float = DEFAULT_TIMEOUT, verbose: bool = False
) -> list[dict]:
    if server.missing_vars:
        raise FetchError(
            f"server '{server.name}': environment variable(s) not set: "
            f"{', '.join(server.missing_vars)}"
        )
    if server.transport != "stdio":
        raise FetchError(f"server '{server.name}': transport '{server.transport}' is not supported")
    # the server process writes here directly, so it must be a real file
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errlog:
        try:
            return _run(server, timeout, errlog)
        except FetchError as exc:
            if not verbose:
                errlog.seek(0)
                exc.stderr = _mask(deque(errlog, STDERR_LINES), server.env)
            raise
        finally:
            if verbose:
                errlog.seek(0)
                for line in _mask(errlog, server.env):
                    print(f"{server.name} | {line}", file=sys.stderr)


def _run(server: Server, timeout: float, errlog) -> list[dict]:
    try:
        return anyio.run(_fetch_stdio, server, timeout, errlog)
    except TimeoutError:
        raise FetchError(f"server '{server.name}': no answer after {timeout:g} s") from None
    except Exception as exc:
        raise FetchError(f"server '{server.name}': {_reason(exc)}") from None


def _mask(lines, env: dict[str, str]) -> list[str]:
    # short values like "1" or "true" would mask unrelated text
    secrets = [v for v in env.values() if len(v) >= 4]
    masked = []
    for line in lines:
        line = line.rstrip("\n")
        for value in secrets:
            line = line.replace(value, "<redacted>")
        masked.append(line)
    return masked


async def _fetch_stdio(server: Server, timeout: float, errlog) -> list[dict]:
    params = StdioServerParameters(command=server.command, args=server.args, env=server.env or None)
    with anyio.fail_after(timeout):
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await _list_all(session)


async def _list_all(session: ClientSession) -> list[dict]:
    tools: list[dict] = []
    seen: set[str] = set()
    cursor = None
    while True:
        params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
        result = await session.list_tools(params=params)
        tools.extend(_tool_dict(tool) for tool in result.tools)
        cursor = result.next_cursor
        if not cursor:
            return tools
        # a server that repeats a cursor would loop forever
        if cursor in seen:
            raise FetchError(f"tools/list repeated cursor {cursor!r}")
        seen.add(cursor)


def _tool_dict(tool: types.Tool) -> dict:
    data = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
    return {
        "name": data["name"],
        "description": data.get("description"),
        "inputSchema": data.get("inputSchema"),
        "annotations": data.get("annotations"),
    }


def _reason(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        return _reason(exc.exceptions[0])
    if isinstance(exc, FileNotFoundError):
        return f"command not found: {exc.filename}"
    return str(exc) or type(exc).__name__
