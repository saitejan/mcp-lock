import json

import pytest

from mcp_lock.config import (
    ConfigError,
    find_config,
    load_servers,
    redact,
    redact_args,
    redact_url,
)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize(
    "name,key",
    [
        (".mcp.json", "mcpServers"),
        (".cursor/mcp.json", "mcpServers"),
        (".vscode/mcp.json", "servers"),
        ("claude_desktop_config.json", "mcpServers"),
    ],
)
def test_formats(tmp_path, name, key):
    write(tmp_path / name, {key: {"fs": {"command": "npx", "args": ["-y", "server-fs"]}}})
    path = find_config(tmp_path)
    assert path == tmp_path / name
    [server] = load_servers(path)
    assert server.name == "fs"
    assert server.transport == "stdio"
    assert server.command == "npx"
    assert server.args == ["-y", "server-fs"]


def test_find_prefers_mcp_json(tmp_path):
    write(tmp_path / ".vscode/mcp.json", {"servers": {}})
    write(tmp_path / ".mcp.json", {"mcpServers": {}})
    assert find_config(tmp_path) == tmp_path / ".mcp.json"


def test_find_without_config(tmp_path):
    with pytest.raises(ConfigError, match="no MCP config"):
        find_config(tmp_path)


def test_http_server(tmp_path):
    path = write(
        tmp_path / ".vscode/mcp.json",
        {"servers": {"api": {"type": "http", "url": "https://example.com/mcp"}}},
    )
    [server] = load_servers(path)
    assert server.transport == "http"
    assert server.url == "https://example.com/mcp"
    assert server.command is None


def test_url_without_type_is_http(tmp_path):
    path = write(tmp_path / ".mcp.json", {"mcpServers": {"api": {"url": "https://x/mcp"}}})
    assert load_servers(path)[0].transport == "http"


def test_expand_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKEN", "s3cret")
    monkeypatch.setenv("ROOT", "/data")
    path = write(
        tmp_path / ".mcp.json",
        {
            "mcpServers": {
                "a": {
                    "command": "run",
                    "args": ["--root", "${ROOT}/files", "--port", "${PORT:-8080}"],
                    "env": {"API_TOKEN": "${TOKEN}"},
                },
                "b": {"url": "https://x/mcp", "headers": {"Authorization": "Bearer ${env:TOKEN}"}},
            }
        },
    )
    a, b = load_servers(path)
    assert a.args == ["--root", "/data/files", "--port", "8080"]
    assert a.env == {"API_TOKEN": "s3cret"}
    assert a.missing_vars == []
    assert b.headers == {"Authorization": "Bearer s3cret"}


def test_missing_var_is_recorded(tmp_path, monkeypatch):
    monkeypatch.delenv("NOPE", raising=False)
    path = write(
        tmp_path / ".mcp.json",
        {"mcpServers": {"a": {"command": "run", "env": {"K": "${NOPE}"}, "args": ["${NOPE}"]}}},
    )
    [server] = load_servers(path)
    assert server.missing_vars == ["NOPE"]
    assert server.env == {"K": ""}


def test_repr_hides_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKEN", "s3cret")
    path = write(
        tmp_path / ".mcp.json",
        {
            "mcpServers": {
                "a": {
                    "url": "https://x/mcp",
                    "headers": {"Authorization": "${TOKEN}"},
                    "env": {"K": "${TOKEN}"},
                }
            }
        },
    )
    assert "s3cret" not in repr(load_servers(path))


def test_fingerprint_keeps_vars_and_env_names_only(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKEN", "s3cret")
    path = write(
        tmp_path / ".mcp.json",
        {
            "mcpServers": {
                "a": {
                    "command": "run",
                    "args": ["--key", "${TOKEN}"],
                    "env": {"Z": "${TOKEN}", "A": "1"},
                },
                "b": {"url": "https://x/${TOKEN}", "headers": {"Authorization": "${TOKEN}"}},
            }
        },
    )
    a, b = load_servers(path)
    assert a.fingerprint == {"command": "run", "args": ["--key", "${TOKEN}"], "env": ["A", "Z"]}
    assert b.fingerprint == {"url": "https://x/${TOKEN}", "headers": ["Authorization"]}
    assert "s3cret" not in repr(a.fingerprint) + repr(b.fingerprint)


def test_only(tmp_path):
    path = write(
        tmp_path / ".mcp.json",
        {"mcpServers": {"a": {"command": "a"}, "b": {"command": "b"}, "c": {"command": "c"}}},
    )
    assert [s.name for s in load_servers(path, only=["c", "a"])] == ["c", "a"]
    with pytest.raises(ConfigError, match="unknown server"):
        load_servers(path, only=["z"])


@pytest.mark.parametrize(
    "content,message",
    [
        ("{not json", "not valid JSON"),
        ("[]", "expected a JSON object"),
        ('{"other": {}}', "no 'mcpServers' or 'servers'"),
        ('{"mcpServers": {"a": "npx"}}', "server 'a': expected a JSON object"),
        ('{"mcpServers": {"a": {}}}', "needs 'command' or 'url'"),
        ('{"mcpServers": {"a": {"command": "x", "args": "y"}}}', "'args' must be a list"),
        ('{"mcpServers": {"a": {"command": "x", "args": [1]}}}', "expected a string"),
        ('{"mcpServers": {"a": {"command": "x", "env": []}}}', "'env' must be an object"),
    ],
)
def test_bad_config(tmp_path, content, message):
    path = tmp_path / ".mcp.json"
    path.write_text(content)
    with pytest.raises(ConfigError, match=message):
        load_servers(path)


def test_unreadable_config(tmp_path):
    with pytest.raises(ConfigError, match="cannot read"):
        load_servers(tmp_path / "missing.json")


def test_redact_args():
    token = "ghp_" + "a1" * 18
    args = [
        "server.js",
        "--api-key",
        "plain-value",
        "--password=hunter2",
        "--token",
        "${TOKEN}",
        "--key=${KEY}",
        token,
        "--secret",
        "--verbose",
        "/Users/me/some/path/to/a/long/directory/name",
        "d41d8cd98f00b204e9800998ecf8427e",
    ]
    assert redact_args(args) == [
        "server.js",
        "--api-key",
        redact("plain-value"),
        f"--password={redact('hunter2')}",
        "--token",
        "${TOKEN}",
        "--key=${KEY}",
        redact(token),
        "--secret",
        "--verbose",
        "/Users/me/some/path/to/a/long/directory/name",
        redact("d41d8cd98f00b204e9800998ecf8427e"),
    ]
    assert redact("hunter2") == "<redacted>"


def test_fingerprint_redacts_secret_args(tmp_path):
    path = write(
        tmp_path / ".mcp.json",
        {"mcpServers": {"a": {"command": "run", "args": ["--token", "s3cret"]}}},
    )
    [server] = load_servers(path)
    assert server.args == ["--token", "s3cret"]
    assert server.fingerprint["args"] == ["--token", redact("s3cret")]


def test_redact_url():
    token = "ghp_" + "a" * 36
    assert redact_url("https://x/mcp") == "https://x/mcp"
    assert (
        redact_url("https://x/mcp?api_key=abc&page=2") == "https://x/mcp?api_key=<redacted>&page=2"
    )
    assert redact_url(f"https://x/mcp?t={token}&flag") == "https://x/mcp?t=<redacted>&flag"
    assert redact_url("https://x/mcp?token=${TOKEN}") == "https://x/mcp?token=${TOKEN}"
    assert redact_url("https://bob:hunter2@x/mcp") == "https://bob:<redacted>@x/mcp"
    assert redact_url("https://bob:${PASS}@x/mcp") == "https://bob:${PASS}@x/mcp"


def test_fingerprint_redacts_secret_url(tmp_path):
    path = write(
        tmp_path / ".mcp.json",
        {"mcpServers": {"a": {"url": "https://x/mcp?key=s3cret"}}},
    )
    [server] = load_servers(path)
    assert server.url == "https://x/mcp?key=s3cret"
    assert server.fingerprint["url"] == "https://x/mcp?key=<redacted>"
