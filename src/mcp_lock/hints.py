import re
from collections import defaultdict
from collections.abc import Iterator

# zero-width, bidi controls, tag characters, and C0 controls except tab and newline
# (a carriage return or an escape sequence can hide text in a terminal)
HIDDEN = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069"
    "\ufeff\U000e0000-\U000e007f]"
)

SUSPICIOUS = re.compile(
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above)"
    r"|(?:do not|don't|never) (?:tell|inform|show|mention)\b[^.\n]{0,30}\buser"
    r"|~/\.ssh|\bid_rsa\b"
    r"|\.env\b"
    r"|\bcredentials?\b",
    re.IGNORECASE,
)


def strings(value: object, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings(item, f"{path}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from strings(item, f"{path}[{i}]")


def tool_hints(tool: dict, other_tools: set[str]) -> list[str]:
    hints = []
    for key in ("name", "description", "inputSchema", "annotations"):
        for path, text in strings(tool.get(key), key):
            if match := HIDDEN.search(text):
                hints.append(f"hidden character U+{ord(match.group()):04X} in {path}")
            if match := SUSPICIOUS.search(text):
                hints.append(f"suspicious text {match.group()!r} in {path}")
            # a plain word match, so a common name like "fetch" can give a false hint
            hints += [
                f"mentions tool '{name}' from another server in {path}"
                for name in sorted(other_tools)
                if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text)
            ]
    return hints


def find_hints(servers: dict[str, list[dict]], new: dict[str, set[str]] | None = None) -> list[str]:
    """Warn about duplicate tool names, and scan the tools in `new` (all tools when None)."""
    owners = defaultdict(list)
    for server, tools in servers.items():
        for tool in tools:
            owners[tool["name"]].append(server)

    hints = [
        f"tool '{name}' is on more than one server: {', '.join(names)}"
        for name, names in sorted(owners.items())
        if len(names) > 1
    ]
    for server, tools in servers.items():
        others = {name for name, names in owners.items() if any(s != server for s in names)}
        for tool in tools:
            if new is not None and tool["name"] not in new.get(server, ()):
                continue
            hints += [
                f"{server}/{tool['name']}: {hint}"
                for hint in tool_hints(tool, others - {tool["name"]})
            ]
    return hints
