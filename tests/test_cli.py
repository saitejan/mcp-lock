import json
import sys
from pathlib import Path

import pytest

from mcp_lock import __version__
from mcp_lock.cli import EXIT_CHANGED, EXIT_ERROR, EXIT_OK, build_parser, main

TEST_SERVER = str(Path(__file__).parent / "server.py")


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_command_is_required():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_check_options():
    args = build_parser().parse_args(
        ["check", "--config", "x.json", "--only", "a", "b", "--json", "--strict"]
    )
    assert args.command == "check"
    assert args.config == "x.json"
    assert args.only == ["a", "b"]
    assert args.json and args.strict


def test_lock_has_no_check_flags():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["lock", "--json"])


def write_config(path, servers):
    path.write_text(json.dumps({"mcpServers": servers}))


def test_lock(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TOKEN", "s3cret")
    server = {"command": sys.executable, "args": [TEST_SERVER], "env": {"TOKEN": "${TOKEN}"}}
    write_config(tmp_path / ".mcp.json", {"test": server})
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "test: 3 tools" in out
    assert "wrote mcp.lock.json" in out

    text = (tmp_path / "mcp.lock.json").read_text()
    assert "s3cret" not in text
    entry = json.loads(text)["servers"]["test"]
    assert entry["env"] == ["TOKEN"]
    assert [t["name"] for t in entry["tools"]] == ["add", "echo", "ping"]

    assert main(["lock"]) == EXIT_OK
    assert (tmp_path / "mcp.lock.json").read_text() == text


def test_lock_only_keeps_other_servers(tmp_path, monkeypatch):
    lock_path = tmp_path / "mcp.lock.json"
    lock_path.write_text(json.dumps({"lockfileVersion": 1, "servers": {"old": {"tools": []}}}))
    write_config(
        tmp_path / ".mcp.json", {"test": {"command": sys.executable, "args": [TEST_SERVER]}}
    )
    monkeypatch.chdir(tmp_path)
    assert main(["lock", "--only", "test"]) == EXIT_OK
    assert list(json.loads(lock_path.read_text())["servers"]) == ["old", "test"]
    assert main(["lock"]) == EXIT_OK
    assert list(json.loads(lock_path.read_text())["servers"]) == ["test"]


def test_lock_fails_without_writing(tmp_path, monkeypatch, capsys):
    write_config(
        tmp_path / ".mcp.json",
        {
            "test": {"command": sys.executable, "args": [TEST_SERVER]},
            "broken": {"command": "mcp-lock-no-such-command"},
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_ERROR
    assert "server 'broken'" in capsys.readouterr().err
    assert not (tmp_path / "mcp.lock.json").exists()


def test_lock_refuses_newer_lockfile(tmp_path, monkeypatch, capsys):
    lock_path = tmp_path / "mcp.lock.json"
    lock_path.write_text('{"lockfileVersion": 99, "servers": {}}')
    write_config(tmp_path / ".mcp.json", {})
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_ERROR
    assert "Upgrade mcp-lock" in capsys.readouterr().err
    assert "99" in lock_path.read_text()


def test_config_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == EXIT_ERROR
    assert "no MCP config found" in capsys.readouterr().err


def locked_dir(tmp_path, monkeypatch):
    write_config(
        tmp_path / ".mcp.json", {"test": {"command": sys.executable, "args": [TEST_SERVER]}}
    )
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_OK
    return tmp_path / "mcp.lock.json"


def edit_lockfile(lock_path, edit):
    data = json.loads(lock_path.read_text())
    edit(data["servers"])
    lock_path.write_text(json.dumps(data))


def test_check_without_lockfile(tmp_path, monkeypatch, capsys):
    write_config(tmp_path / ".mcp.json", {})
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == EXIT_ERROR
    assert "Run 'mcp-lock lock' first" in capsys.readouterr().err


def test_check_no_change(tmp_path, monkeypatch, capsys):
    locked_dir(tmp_path, monkeypatch)
    capsys.readouterr()
    assert main(["check"]) == EXIT_OK
    assert capsys.readouterr().out == "test: no change\n"


def test_check_changed_description(tmp_path, monkeypatch, capsys):
    lock_path = locked_dir(tmp_path, monkeypatch)
    edit_lockfile(lock_path, lambda s: s["test"]["tools"][1].update(description="Old text."))
    capsys.readouterr()
    assert main(["check"]) == EXIT_CHANGED
    out = capsys.readouterr().out
    assert "  ~ echo" in out
    assert "      -Old text." in out
    assert "      +Echo the text back." in out


def test_check_added_and_removed_servers(tmp_path, monkeypatch, capsys):
    lock_path = locked_dir(tmp_path, monkeypatch)
    edit_lockfile(lock_path, lambda s: s.update(gone=s["test"]))
    write_config(
        tmp_path / ".mcp.json",
        {
            "test": {"command": sys.executable, "args": [TEST_SERVER]},
            "new": {"command": "mcp-lock-no-such-command"},
        },
    )
    capsys.readouterr()
    assert main(["check"]) == EXIT_CHANGED
    out = capsys.readouterr().out
    assert "new: not in the lockfile" in out
    assert "gone: in the lockfile, not in the config" in out

    assert main(["check", "--only", "test"]) == EXIT_OK


def test_check_unreachable_fails_only_with_strict(tmp_path, monkeypatch, capsys):
    lock_path = locked_dir(tmp_path, monkeypatch)
    write_config(
        tmp_path / ".mcp.json",
        {"test": {"command": sys.executable, "args": [TEST_SERVER], "env": {"T": "${UNSET_X}"}}},
    )
    monkeypatch.delenv("UNSET_X", raising=False)
    edit_lockfile(lock_path, lambda s: s["test"].update(env=["T"]))
    capsys.readouterr()
    assert main(["check"]) == EXIT_OK
    assert "warning: server 'test': environment variable(s) not set: UNSET_X" in (
        capsys.readouterr().out
    )
    assert main(["check", "--strict"]) == EXIT_ERROR


def test_check_json(tmp_path, monkeypatch, capsys):
    lock_path = locked_dir(tmp_path, monkeypatch)
    edit_lockfile(lock_path, lambda s: s["test"]["tools"].pop())
    capsys.readouterr()
    assert main(["check", "--json"]) == EXIT_CHANGED
    report = json.loads(capsys.readouterr().out)
    assert report["changed"] is True
    [server] = report["servers"]
    assert server["status"] == "changed"
    assert server["added"] == ["ping"]


def test_check_invalid_lockfile_entry(tmp_path, monkeypatch, capsys):
    lock_path = locked_dir(tmp_path, monkeypatch)
    edit_lockfile(lock_path, lambda s: s.update(test={"tools": "x"}))
    assert main(["check"]) == EXIT_ERROR
    assert "invalid entry in lockfile" in capsys.readouterr().err


def test_hints_for_same_tool_on_two_servers(tmp_path, monkeypatch, capsys):
    server = {"command": sys.executable, "args": [TEST_SERVER]}
    write_config(tmp_path / ".mcp.json", {"a": server, "b": server})
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_OK
    assert "hint: tool 'echo' is on more than one server: a, b" in capsys.readouterr().err

    assert main(["check"]) == EXIT_OK
    assert "hint: tool 'echo' is on more than one server: a, b" in capsys.readouterr().out
    assert main(["check", "--json"]) == EXIT_OK
    hints = json.loads(capsys.readouterr().out)["hints"]
    assert len(hints) == 3


def test_lock_redacts_secret_args(tmp_path, monkeypatch, capsys):
    server = {"command": sys.executable, "args": [TEST_SERVER, "--token", "s3cret"]}
    write_config(tmp_path / ".mcp.json", {"test": server})
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_OK
    assert "test: an argument or URL looks like it holds a secret" in capsys.readouterr().err
    assert "s3cret" not in (tmp_path / "mcp.lock.json").read_text()

    server["args"][-1] = "n3w"
    write_config(tmp_path / ".mcp.json", {"test": server})
    assert main(["check"]) == EXIT_OK


CRASH = ["-c", "import sys; print('boom', file=sys.stderr); sys.exit(1)"]


def test_lock_shows_stderr_of_failed_server(tmp_path, monkeypatch, capsys):
    write_config(tmp_path / ".mcp.json", {"test": {"command": sys.executable, "args": CRASH}})
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_ERROR
    assert "\n  | boom\n" in capsys.readouterr().err


def test_check_shows_stderr_of_unreachable_server(tmp_path, monkeypatch, capsys):
    locked_dir(tmp_path, monkeypatch)
    write_config(tmp_path / ".mcp.json", {"test": {"command": sys.executable, "args": CRASH}})
    capsys.readouterr()
    assert main(["check"]) == EXIT_OK
    assert "\n  | boom" in capsys.readouterr().out
    assert main(["check", "--json"]) == EXIT_OK
    [server] = json.loads(capsys.readouterr().out)["servers"]
    assert server["stderr"] == ["boom"]


def test_verbose_shows_stderr(tmp_path, monkeypatch, capsys):
    write_config(tmp_path / ".mcp.json", {"test": {"command": sys.executable, "args": CRASH}})
    monkeypatch.chdir(tmp_path)
    assert main(["lock", "--verbose"]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert "test | boom" in err
    assert "  | boom" not in err


def test_lock_and_check_http_server(auth_url, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TOKEN", "t0ken-value")
    servers = {
        "remote": {"url": auth_url, "headers": {"Authorization": "Bearer ${TOKEN}"}},
        "oauth": {"type": "http", "url": auth_url},
    }
    write_config(tmp_path / ".mcp.json", servers)
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_OK
    captured = capsys.readouterr()
    assert "remote: 3 tools" in captured.out
    assert "warning: server 'oauth': needs OAuth" in captured.err

    locked = json.loads((tmp_path / "mcp.lock.json").read_text())["servers"]
    assert list(locked) == ["remote"]
    assert locked["remote"]["headers"] == ["Authorization"]
    assert "t0ken-value" not in json.dumps(locked)

    assert main(["check", "--strict"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "remote: no change" in out
    assert "warning: server 'oauth': needs OAuth" in out
