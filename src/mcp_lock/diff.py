import difflib

from mcp_lock.lockfile import LockfileError, canonical_json, tool_entry


def changed_paths(old: object, new: object, path: str) -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        paths = []
        for key in sorted(old.keys() | new.keys()):
            sub = f"{path}.{key}"
            if key in old and key in new:
                paths += changed_paths(old[key], new[key], sub)
            else:
                paths.append(sub)
        return paths
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        paths = []
        for i, (a, b) in enumerate(zip(old, new, strict=True)):
            paths += changed_paths(a, b, f"{path}[{i}]")
        return paths
    # canonical JSON keeps 1 and true apart, == does not
    return [] if canonical_json(old) == canonical_json(new) else [path]


def description_diff(old: str | None, new: str | None) -> list[str]:
    return list(
        difflib.unified_diff(
            (old or "").splitlines(), (new or "").splitlines(), "locked", "live", lineterm=""
        )
    )


def compare_tool(old: dict, new: dict) -> dict:
    paths = []
    for key in ("inputSchema", "annotations"):
        paths += changed_paths(old.get(key), new.get(key), key)
    change = {"name": new["name"], "paths": paths}
    if old.get("description") != new.get("description"):
        change["description"] = description_diff(old.get("description"), new.get("description"))
    return change


def locked_tools(name: str, entry: object) -> dict[str, dict]:
    tools = entry.get("tools") if isinstance(entry, dict) else None
    if not isinstance(tools, list) or not all(
        isinstance(t, dict) and isinstance(t.get("name"), str) for t in tools
    ):
        raise LockfileError(f"server '{name}': invalid entry in lockfile")
    return {t["name"]: t for t in tools}


def compare_server(name: str, locked: dict, live: dict) -> dict:
    old = locked_tools(name, locked)
    new = {t["name"]: t for t in live["tools"]}
    start_old = {k: v for k, v in locked.items() if k != "tools"}
    start_new = {k: v for k, v in live.items() if k != "tools"}
    result = {
        "name": name,
        "start": [p.removeprefix(".") for p in changed_paths(start_old, start_new, "")],
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        # hash the locked content again, so a hand-edited lockfile cannot hide a change
        "changed": [
            compare_tool(old[n], new[n])
            for n in sorted(old.keys() & new.keys())
            if tool_entry(old[n])["sha256"] != new[n]["sha256"]
        ],
    }
    changed = any(result[k] for k in ("start", "added", "removed", "changed"))
    result["status"] = "changed" if changed else "unchanged"
    return result


def format_text(results: list[dict]) -> str:
    lines = []
    for r in results:
        name, status = r["name"], r["status"]
        if status == "added":
            lines.append(f"{name}: not in the lockfile, run 'mcp-lock lock --only {name}'")
        elif status == "removed":
            lines.append(f"{name}: in the lockfile, not in the config")
        elif status == "skipped":
            lines.append(f"warning: {r['error']}")
        elif status == "unreachable":
            lines.append(f"warning: {r['error']}")
            lines += [f"  | {line}" for line in r.get("stderr", [])]
        elif status == "unchanged":
            lines.append(f"{name}: no change")
        else:
            lines.append(f"{name}: changed")
            if r["start"]:
                lines.append(f"  start command: {', '.join(r['start'])}")
            lines += [f"  + {tool}" for tool in r["added"]]
            lines += [f"  - {tool}" for tool in r["removed"]]
            for tool in r["changed"]:
                lines.append(f"  ~ {tool['name']}")
                lines += [f"      {line}" for line in tool.get("description", [])]
                lines += [f"    {path}" for path in tool["paths"]]
    return "\n".join(lines)
