import os
import sys
import threading
from collections import deque
from collections.abc import Iterator

import anyio
import httpx2
from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client

from mcp_lock.config import Server

DEFAULT_TIMEOUT = 20.0
STDERR_LINES = 20


class FetchError(Exception):
    def __init__(self, message: str, stderr: list[str] | None = None):
        super().__init__(message)
        self.stderr = stderr or []


class AuthRequired(FetchError):
    pass


def fetch_tools(
    server: Server, timeout: float = DEFAULT_TIMEOUT, verbose: bool = False
) -> list[dict]:
    if server.missing_vars:
        raise FetchError(
            f"server '{server.name}': environment variable(s) not set: "
            f"{', '.join(server.missing_vars)}"
        )
    if server.transport == "http":
        return _fetch_http(server, timeout)
    if server.transport != "stdio":
        raise FetchError(f"server '{server.name}': transport '{server.transport}' is not supported")
    lines: deque[str] = deque(maxlen=STDERR_LINES)
    read_fd, write_fd = os.pipe()
    reader = threading.Thread(
        target=_read_stderr, args=(read_fd, server, lines, verbose), daemon=True
    )
    reader.start()
    try:
        # the server process writes here directly, so it must be a real file
        with open(write_fd, "w") as errlog:
            return _run(server, timeout, _fetch_stdio, errlog)
    except FetchError as exc:
        reader.join(timeout=1)
        if not verbose:
            exc.stderr = list(lines)
        raise
    finally:
        # a child of the server can keep the pipe open, so do not wait for it forever
        reader.join(timeout=1)


def _fetch_http(server: Server, timeout: float) -> list[dict]:
    statuses: list[int] = []
    try:
        return _run(server, timeout, _list_http, statuses)
    except FetchError:
        # with static auth headers a 401 means a wrong token, not OAuth
        if 401 in statuses and not any(k.lower() == "authorization" for k in server.headers):
            raise AuthRequired(
                f"server '{server.name}': needs OAuth, which mcp-lock does not support. Skipped."
            ) from None
        raise


def _read_stderr(fd: int, server: Server, lines: deque[str], verbose: bool) -> None:
    with open(fd, encoding="utf-8", errors="replace") as pipe:
        for line in _mask(pipe, server):
            lines.append(line)
            if verbose:
                print(f"{server.name} | {line}", file=sys.stderr, flush=True)


def _run(server: Server, timeout: float, fetch, *args) -> list[dict]:
    try:
        return anyio.run(fetch, server, timeout, *args)
    except TimeoutError:
        raise FetchError(f"server '{server.name}': no answer after {timeout:g} s") from None
    except Exception as exc:
        [reason] = _mask([_reason(exc)], server)
        raise FetchError(f"server '{server.name}': {reason}") from None


def _mask(lines, server: Server) -> Iterator[str]:
    # short values like "1" or "true" would mask unrelated text
    secrets = [v for v in (*server.env.values(), *server.headers.values()) if len(v) >= 4]
    for line in lines:
        line = line.rstrip("\n")
        if server.url:
            line = line.replace(server.url, server.fingerprint.get("url", "<redacted>"))
        for value in secrets:
            line = line.replace(value, "<redacted>")
        yield line


async def _fetch_stdio(server: Server, timeout: float, errlog) -> list[dict]:
    params = StdioServerParameters(command=server.command, args=server.args, env=server.env or None)
    with anyio.fail_after(timeout):
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await _list_all(session)


async def _list_http(server: Server, timeout: float, statuses: list[int]) -> list[dict]:
    async def record(response: httpx2.Response) -> None:
        statuses.append(response.status_code)

    client = httpx2.AsyncClient(headers=server.headers, event_hooks={"response": [record]})
    with anyio.fail_after(timeout):
        async with client, streamable_http_client(server.url, http_client=client) as (read, write):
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
