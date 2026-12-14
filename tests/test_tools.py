import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mcp_lock.config import Server
from mcp_lock.tools import AuthRequired, FetchError, fetch_tools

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


def test_unknown_transport():
    with pytest.raises(FetchError, match="transport 'sse'"):
        fetch_tools(Server(name="test", transport="sse", url="https://example.com/sse"))


NOISY = (
    "import os, sys\n"
    "for i in range(30): print(f'line {i}', file=sys.stderr)\n"
    "print('token is', os.environ['TOKEN'], file=sys.stderr)\n"
    "sys.exit(1)"
)


def test_failure_keeps_last_stderr_lines():
    server = stdio("-c", NOISY, env={"TOKEN": "s3cret-value", "DEBUG": "1"})
    with pytest.raises(FetchError) as info:
        fetch_tools(server, timeout=5)
    lines = info.value.stderr
    assert len(lines) == 20
    assert lines[0] == "line 11"
    assert lines[-1] == "token is <redacted>"
    assert "s3cret-value" not in str(info.value)


def test_verbose_prints_all_stderr_lines(capsys):
    with pytest.raises(FetchError) as info:
        fetch_tools(stdio("-c", NOISY, env={"TOKEN": "s3cret-value"}), timeout=5, verbose=True)
    assert info.value.stderr == []
    err = capsys.readouterr().err
    assert "test | line 0\n" in err
    assert "test | token is <redacted>\n" in err
    assert "s3cret-value" not in err


HANGS = "import sys, time\nprint('starting', file=sys.stderr, flush=True)\ntime.sleep(30)"


def test_verbose_prints_while_server_runs(monkeypatch):
    printed = []

    class Recorder:
        def write(self, text):
            printed.append((time.monotonic(), text))

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stderr", Recorder())
    with pytest.raises(FetchError):
        fetch_tools(stdio("-c", HANGS), timeout=2, verbose=True)
    done = time.monotonic()
    [(at, _)] = [(at, text) for at, text in printed if text == "test | starting"]
    assert done - at > 1


def start_http_server(*args) -> tuple[subprocess.Popen, str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable, TEST_SERVER, "http", str(port), *args])
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc, f"http://127.0.0.1:{port}/mcp"
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("test http server did not start")


@pytest.fixture(scope="module")
def http_url():
    proc, url = start_http_server()
    yield url
    proc.kill()


@pytest.fixture(scope="module")
def auth_url():
    proc, url = start_http_server("t0ken-value")
    yield url
    proc.kill()


def http(url, **kwargs):
    return Server(name="test", transport="http", url=url, **kwargs)


def test_http_follows_cursor(http_url):
    tools = fetch_tools(http(http_url))
    assert [t["name"] for t in tools] == ["add", "echo", "ping"]


def test_http_sends_static_headers(auth_url):
    server = http(auth_url, headers={"Authorization": "Bearer t0ken-value"})
    assert len(fetch_tools(server)) == 3


def test_http_without_token_needs_oauth(auth_url):
    with pytest.raises(AuthRequired, match="needs OAuth"):
        fetch_tools(http(auth_url))


def test_http_wrong_token_is_an_error(auth_url):
    server = http(auth_url, headers={"Authorization": "Bearer wr0ng-value"})
    with pytest.raises(FetchError) as info:
        fetch_tools(server, timeout=5)
    assert not isinstance(info.value, AuthRequired)
    assert "wr0ng-value" not in str(info.value)


def test_http_error_hides_url_secret():
    server = http(
        "http://127.0.0.1:1/mcp?key=s3cret-value",
        fingerprint={"url": "http://127.0.0.1:1/mcp?key=<redacted>"},
    )
    with pytest.raises(FetchError) as info:
        fetch_tools(server, timeout=5)
    assert "s3cret-value" not in str(info.value)
