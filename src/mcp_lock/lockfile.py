import hashlib
import json
import os
from pathlib import Path

from mcp_lock.config import Server

LOCKFILE_NAME = "mcp.lock.json"
LOCKFILE_VERSION = 1


class LockfileError(Exception):
    pass


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def tool_entry(tool: dict) -> dict:
    entry = {key: tool.get(key) for key in ("name", "description", "inputSchema", "annotations")}
    entry["sha256"] = hashlib.sha256(canonical_json(entry).encode()).hexdigest()
    return entry


def server_entry(server: Server, tools: list[dict]) -> dict:
    return {
        "transport": server.transport,
        **server.fingerprint,
        "tools": sorted((tool_entry(t) for t in tools), key=lambda t: t["name"]),
    }


def read_lockfile(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LockfileError(f"cannot read {path}: {exc.strerror}") from None
    except json.JSONDecodeError as exc:
        raise LockfileError(f"{path} is not valid JSON: {exc}") from None

    if not isinstance(data, dict) or not isinstance(data.get("servers"), dict):
        raise LockfileError(f"{path}: no 'servers' object")
    version = data.get("lockfileVersion")
    if not isinstance(version, int) or version < 1:
        raise LockfileError(f"{path}: 'lockfileVersion' must be a positive integer")
    if version > LOCKFILE_VERSION:
        raise LockfileError(
            f"{path} has lockfileVersion {version}, this mcp-lock reads up to "
            f"{LOCKFILE_VERSION}. Upgrade mcp-lock."
        )
    return data


def write_lockfile(path: Path, servers: dict[str, dict]) -> None:
    data = {"lockfileVersion": LOCKFILE_VERSION, "servers": servers}
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
