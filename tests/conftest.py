import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

TEST_SERVER = str(Path(__file__).parent / "server.py")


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


@pytest.fixture(scope="session")
def http_url():
    proc, url = start_http_server()
    yield url
    proc.kill()


@pytest.fixture(scope="session")
def auth_url():
    proc, url = start_http_server("t0ken-value")
    yield url
    proc.kill()
