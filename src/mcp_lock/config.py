import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_FILES = (
    ".mcp.json",
    ".cursor/mcp.json",
    ".vscode/mcp.json",
    "claude_desktop_config.json",
)

# ${VAR}, ${VAR:-default} and the VS Code form ${env:VAR}
VAR_PATTERN = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")

SECRET_NAME = r"[\w-]*(?:token|key|secret|password|passwd)"
SECRET_FLAG = re.compile(rf"--?{SECRET_NAME}", re.IGNORECASE)
SECRET_PARAM = re.compile(SECRET_NAME, re.IGNORECASE)
SECRET_VALUE = re.compile(
    r"\b(?:sk-|sk_live_|ghp_|gho_|ghs_|github_pat_|xox[abprs]-|glpat-|AKIA)[\w-]{8,}"
)
LONG_TOKEN = re.compile(r"(?=.*[A-Za-z])(?=.*\d)[\w+=.-]{32,}")
REDACTED = "<redacted>"


class ConfigError(Exception):
    pass


@dataclass
class Server:
    name: str
    transport: str
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict, repr=False)
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    missing_vars: list[str] = field(default_factory=list)
    fingerprint: dict = field(default_factory=dict)


def find_config(directory: Path) -> Path:
    for name in CONFIG_FILES:
        path = directory / name
        if path.is_file():
            return path
    raise ConfigError(f"no MCP config found in {directory} (looked for {', '.join(CONFIG_FILES)})")


def load_servers(path: Path, only: list[str] | None = None) -> list[Server]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from None

    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a JSON object")
    entries = data.get("mcpServers", data.get("servers"))
    if not isinstance(entries, dict):
        raise ConfigError(f"{path}: no 'mcpServers' or 'servers' object")

    if only:
        unknown = [name for name in only if name not in entries]
        if unknown:
            raise ConfigError(f"{path}: unknown server(s): {', '.join(unknown)}")
        entries = {name: entries[name] for name in only}

    return [parse_server(name, entry) for name, entry in entries.items()]


def parse_server(name: str, entry: object) -> Server:
    if not isinstance(entry, dict):
        raise ConfigError(f"server '{name}': expected a JSON object")

    missing: list[str] = []

    def expand(value: object) -> str:
        if not isinstance(value, str):
            raise ConfigError(f"server '{name}': expected a string, got {type(value).__name__}")
        return expand_vars(value, missing)

    def expand_map(key: str) -> dict[str, str]:
        value = entry.get(key)
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ConfigError(f"server '{name}': '{key}' must be an object")
        return {k: expand(v) for k, v in value.items()}

    command = entry.get("command")
    url = entry.get("url")
    if command is None and url is None:
        raise ConfigError(f"server '{name}': needs 'command' or 'url'")

    args = entry.get("args")
    if args is None:
        args = []
    if not isinstance(args, list):
        raise ConfigError(f"server '{name}': 'args' must be a list")

    transport = entry.get("type") or ("stdio" if command is not None else "http")
    if transport == "streamable-http":
        transport = "http"

    expanded_args = [expand(a) for a in args]
    env = expand_map("env")
    headers = expand_map("headers")
    # Keep ${VAR} unexpanded so the lockfile is the same on every machine and holds no secrets.
    if transport == "stdio":
        fingerprint = {"command": command, "args": redact_args(args), "env": sorted(env)}
    else:
        fingerprint = {"url": redact_url(url), "headers": sorted(headers)}

    return Server(
        name=name,
        transport=transport,
        command=expand(command) if command is not None else None,
        args=expanded_args,
        env=env,
        url=expand(url) if url is not None else None,
        headers=headers,
        missing_vars=sorted(set(missing)),
        fingerprint=fingerprint,
    )


def expand_vars(text: str, missing: list[str]) -> str:
    def replace(match: re.Match) -> str:
        name, default = match.group(1), match.group(2)
        value = os.environ.get(name)
        if value is None:
            if default is not None:
                return default
            missing.append(name)
            return ""
        return value

    return VAR_PATTERN.sub(replace, text)


def redact(value: str) -> str:
    # no hash: an unsalted hash of a weak password can be guessed offline
    return REDACTED


def looks_secret(value: str) -> bool:
    if "${" in value:
        return False
    return bool(SECRET_VALUE.search(value) or LONG_TOKEN.fullmatch(value))


def redact_args(args: list[str]) -> list[str]:
    redacted = []
    after_flag = False
    for arg in args:
        flag, eq, value = arg.partition("=")
        if eq and value and "${" not in value and SECRET_FLAG.fullmatch(flag):
            redacted.append(f"{flag}={redact(value)}")
        elif (after_flag and not arg.startswith("-") and "${" not in arg) or looks_secret(arg):
            redacted.append(redact(arg))
        else:
            redacted.append(arg)
        after_flag = SECRET_FLAG.fullmatch(arg) is not None
    return redacted


def redact_url(url: str) -> str:
    base, q, query = url.partition("?")
    scheme, sep, rest = base.partition("://")
    userinfo, at, host = rest.rpartition("@")
    user, colon, password = userinfo.partition(":")
    if password and "${" not in password:
        base = f"{scheme}{sep}{user}:{redact(password)}@{host}"
    params = []
    for param in query.split("&") if query else []:
        name, eq, value = param.partition("=")
        if value and "${" not in value and (SECRET_PARAM.fullmatch(name) or looks_secret(value)):
            param = f"{name}={redact(value)}"
        params.append(param)
    return base + q + "&".join(params)
