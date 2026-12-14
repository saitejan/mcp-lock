import argparse
import json
import sys
from pathlib import Path

from mcp_lock import __version__
from mcp_lock.config import REDACTED, ConfigError, Server, find_config, load_servers
from mcp_lock.diff import compare_server, format_text
from mcp_lock.hints import find_hints
from mcp_lock.lockfile import (
    LOCKFILE_NAME,
    LockfileError,
    read_lockfile,
    server_entry,
    write_lockfile,
)
from mcp_lock.tools import AuthRequired, FetchError, fetch_tools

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
    common.add_argument("--verbose", action="store_true", help="show the stderr of each server")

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
        servers = load_servers(path, args.only)
        if args.command == "lock":
            return lock(path.parent / LOCKFILE_NAME, servers, args)
        return check(path.parent / LOCKFILE_NAME, servers, args)
    except (ConfigError, LockfileError) as exc:
        print(f"mcp-lock: {exc}", file=sys.stderr)
        return EXIT_ERROR


def lock(lock_path: Path, servers: list[Server], args: argparse.Namespace) -> int:
    entries = {}
    if lock_path.exists():
        # read it even when we replace it, so we never overwrite a newer lockfile version
        old = read_lockfile(lock_path)
        if args.only:
            entries = old["servers"]

    live = {}
    failed = False
    for server in servers:
        try:
            tools = fetch_tools(server, verbose=args.verbose)
        except AuthRequired as exc:
            print(f"warning: {exc}", file=sys.stderr)
            continue
        except FetchError as exc:
            print(f"mcp-lock: {exc}", file=sys.stderr)
            for line in exc.stderr:
                print(f"  | {line}", file=sys.stderr)
            failed = True
            continue
        entries[server.name] = server_entry(server, tools)
        live[server.name] = entries[server.name]["tools"]
        print(f"{server.name}: {len(tools)} tool{'' if len(tools) == 1 else 's'}")
        if REDACTED in json.dumps(server.fingerprint):
            print(
                f"hint: {server.name}: an argument or URL looks like it holds a secret. The "
                "lockfile does not keep it. Move the value to an environment variable and use "
                "${VAR}.",
                file=sys.stderr,
            )

    if failed:
        print(
            f"mcp-lock: {lock_path} not written. "
            "Fix the servers above or leave them out with --only.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    for hint in find_hints(live):
        print(f"hint: {hint}", file=sys.stderr)
    try:
        write_lockfile(lock_path, entries)
    except OSError as exc:
        print(f"mcp-lock: cannot write {lock_path}: {exc.strerror}", file=sys.stderr)
        return EXIT_ERROR
    try:
        shown = lock_path.relative_to(Path.cwd())
    except ValueError:
        shown = lock_path
    print(f"wrote {shown}")
    return EXIT_OK


def check(lock_path: Path, servers: list[Server], args: argparse.Namespace) -> int:
    if not lock_path.exists():
        raise LockfileError(f"{lock_path} not found. Run 'mcp-lock lock' first.")
    locked = read_lockfile(lock_path)["servers"]

    results = []
    live = {}
    for server in servers:
        if server.name not in locked:
            results.append(added_or_skipped(server, args.verbose))
            continue
        try:
            tools = fetch_tools(server, verbose=args.verbose)
        except FetchError as exc:
            results.append(
                {
                    "name": server.name,
                    "status": "unreachable",
                    "error": str(exc),
                    "stderr": exc.stderr,
                }
            )
            continue
        entry = server_entry(server, tools)
        live[server.name] = entry["tools"]
        results.append(compare_server(server.name, locked[server.name], entry))
    if not args.only:
        names = {server.name for server in servers}
        results += [{"name": n, "status": "removed"} for n in sorted(locked.keys() - names)]

    changed = any(r["status"] in ("added", "removed", "changed") for r in results)
    new = {
        r["name"]: {*r["added"], *(c["name"] for c in r["changed"])}
        for r in results
        if r["name"] in live
    }
    hints = find_hints(live, new)
    if args.json:
        report = {"changed": changed, "servers": results, "hints": hints}
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif results:
        print(format_text(results))
        for hint in hints:
            print(f"hint: {hint}")

    if args.strict and any(r["status"] == "unreachable" for r in results):
        return EXIT_ERROR
    return EXIT_CHANGED if changed else EXIT_OK


def added_or_skipped(server: Server, verbose: bool) -> dict:
    # lock leaves OAuth servers out, so they must not show up as new on every check
    if server.transport == "http":
        try:
            fetch_tools(server, verbose=verbose)
        except AuthRequired as exc:
            return {"name": server.name, "status": "skipped", "error": str(exc)}
        except FetchError:
            pass
    return {"name": server.name, "status": "added"}
