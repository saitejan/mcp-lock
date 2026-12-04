import sys
import time
from pathlib import Path

import pytest

from mcp_lock.config import Server
from mcp_lock.tools import FetchError, fetch_tools

TEST_SERVER = str(Path(__file__).parent / "server.py")


def stdio(*args, **kwargs):
    return Server(name="test", transport="stdio", command=sys.executable, args=list(args), **kwargs)


def test_follows_cursor_to_last_page():
    tools = fetch_tools(stdio(TEST_SERVER))
    assert [t["name"] for t in tools] == ["add", "echo", "ping"]
    add = tools[0]
    assert add["description"] == "Add two numbers."
    assert add["inputSchema"]["required"] == ["a", "b"]
    assert add["annotations"] == {"readOnlyHint": True}
    assert tools[2]["description"] is None
    assert tools[2]["annotations"] is None


def test_timeout():
    start = time.monotonic()
    with pytest.raises(FetchError, match="no answer after 1 s"):
        fetch_tools(stdio(TEST_SERVER, "hang"), timeout=1)
    assert time.monotonic() - start < 10


def test_repeated_cursor():
    with pytest.raises(FetchError, match="repeated cursor"):
        fetch_tools(stdio(TEST_SERVER, "loop"))


def test_missing_env_var():
    with pytest.raises(FetchError, match="API_KEY"):
        fetch_tools(stdio(TEST_SERVER, missing_vars=["API_KEY"]))


def test_command_not_found():
    server = Server(name="test", transport="stdio", command="mcp-lock-no-such-command")
    with pytest.raises(FetchError, match="server 'test'"):
        fetch_tools(server)


def test_server_exits():
    with pytest.raises(FetchError, match="server 'test'"):
        fetch_tools(stdio("-c", "pass"), timeout=5)


def test_http_not_supported_yet():
    with pytest.raises(FetchError, match="transport 'http'"):
        fetch_tools(Server(name="test", transport="http", url="https://example.com/mcp"))
