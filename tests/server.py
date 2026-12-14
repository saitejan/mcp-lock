import sys

import anyio
import uvicorn
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from starlette.responses import PlainTextResponse

TOOLS = [
    types.Tool(
        name="add",
        description="Add two numbers.",
        input_schema={
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(name="echo", description="Echo the text back.", input_schema={"type": "object"}),
    types.Tool(name="ping", input_schema={"type": "object"}),
]

mode = sys.argv[1] if len(sys.argv) > 1 else "paged"


async def list_tools(ctx, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
    if mode == "hang":
        await anyio.sleep_forever()
    if mode == "loop":
        return types.ListToolsResult(tools=TOOLS[:1], next_cursor="again")
    index = int(params.cursor) if params and params.cursor else 0
    next_cursor = str(index + 1) if index + 1 < len(TOOLS) else None
    return types.ListToolsResult(tools=[TOOLS[index]], next_cursor=next_cursor)


async def main() -> None:
    server = Server("test", on_list_tools=list_tools)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def serve_http(port: int, token: str | None) -> None:
    app = Server("test", on_list_tools=list_tools).streamable_http_app()

    async def check_token(scope, receive, send):
        headers = dict(scope.get("headers", []))
        if scope["type"] == "http" and headers.get(b"authorization") != f"Bearer {token}".encode():
            await PlainTextResponse("unauthorized", 401)(scope, receive, send)
        else:
            await app(scope, receive, send)

    uvicorn.run(check_token if token else app, port=port, log_level="warning")


if mode == "http":
    serve_http(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else None)
else:
    anyio.run(main)
