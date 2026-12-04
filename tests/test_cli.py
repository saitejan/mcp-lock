import pytest

from mcp_lock import __version__
from mcp_lock.cli import EXIT_ERROR, build_parser, main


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


def test_unfinished_command_exits_with_error(tmp_path, monkeypatch):
    (tmp_path / ".mcp.json").write_text('{"mcpServers": {"a": {"command": "a"}}}')
    monkeypatch.chdir(tmp_path)
    assert main(["lock"]) == EXIT_ERROR


def test_config_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == EXIT_ERROR
    assert "no MCP config found" in capsys.readouterr().err
