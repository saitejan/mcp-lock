import anyio
from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_lock.config import Server

DEFAULT_TIMEOUT = 20.0


class FetchError(Exception):
    pass


def fetch_tools(server: Server, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    if server.missing_vars:
        raise FetchError(
            f"server '{server.name}': environment variable(s) not set: "
            f"{', '.join(server.missing_vars)}"
        )
    if server.transport != "stdio":
        raise FetchError(f"server '{server.name}': transport '{server.transport}' is not supported")
    try:
        return anyio.run(_fetch_stdio, server, timeout)
    except TimeoutError:
        raise FetchError(f"server '{server.name}': no answer after {timeout:g} s") from None
    except Exception as exc:
        raise FetchError(f"server '{server.name}': {_reason(exc)}") from None


async def _fetch_stdio(server: Server, timeout: float) -> list[dict]:
    params = StdioServerParameters(command=server.command, args=server.args, env=server.env or None)
    with anyio.fail_after(timeout):
        async with stdio_client(params) as (read, write):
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
