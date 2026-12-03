import argparse
import sys
from pathlib import Path

from mcp_lock import __version__
from mcp_lock.config import ConfigError, find_config, load_servers

EXIT_OK = 0
EXIT_CHANGED = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-lock",
        description="Lock the tool definitions of your MCP servers.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", metavar="PATH", help="MCP config file to read")
    common.add_argument(
        "--only", nargs="+", metavar="NAME", help="only use these servers from the config"
    )

    sub.add_parser("lock", parents=[common], help="write mcp.lock.json from the live servers")
    check = sub.add_parser(
        "check", parents=[common], help="compare the live servers with mcp.lock.json"
    )
    check.add_argument("--json", action="store_true", help="print the result as JSON")
    check.add_argument("--strict", action="store_true", help="fail when a server cannot be reached")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        path = Path(args.config) if args.config else find_config(Path.cwd())
        load_servers(path, args.only)
    except ConfigError as exc:
        print(f"mcp-lock: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(f"mcp-lock: '{args.command}' is not available in this version", file=sys.stderr)
    return EXIT_ERROR
