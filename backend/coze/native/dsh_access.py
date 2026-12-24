"""Project-owned MCP definitions and physical Windows grants for the private DSH runtime."""
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import urlsplit

RUNTIME = Path(__file__).resolve().parents[3] / ".runtime"
REGISTRY = RUNTIME / "dsh-mcp.json"
DESKTOP = "chipflow_eda"
DESKTOP_TOOL = "run_eda"


def windows_root(value):
    # Reject relative paths, device paths, UNC shares, drive roots and ambiguous components
    # before crossing the WSL/Windows boundary. Windows checks the physical directory again.
    if (not isinstance(value, str) or len(value.encode()) > 2048
            or not re.fullmatch(r'[a-zA-Z]:\\[^\\/:*?"<>|\x00-\x1f]+(?:\\[^\\/:*?"<>|\x00-\x1f]+)*', value)
            or any(p.endswith((".", " ")) or PureWindowsPath(p).is_reserved() for p in value[3:].split("\\"))):
        raise ValueError("Invalid extra writable directory")
    return value


def physical_root(value):
    path = Path(windows_root(value))
    if not path.is_dir() or path.resolve(strict=True) != path or any(
            getattr(parent.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400
            for parent in (path, *path.parents)):
        raise ValueError("Expected a physical directory, not a link")
    return str(path)


def tool_name(server, name):
    # dsh-mcp-client's publicToolName for the supported identifier alphabet.
    result = f"mcp__{server}__{name}"
    if len(result) <= 64:
        return result
    suffix = hashlib.sha256(f"{server}\0{name}".encode()).hexdigest()[:12]
    return result[:51] + "_" + suffix


def project_servers(path=REGISTRY):
    """Never load personal DSH configuration or accept connection details from a graph."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    servers = data["servers"]
    if not isinstance(servers, dict) or len(servers) > 31:
        raise ValueError("Invalid MCP server manifest")
    for name, entry in servers.items():
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name) or "__" in name or name == DESKTOP
                or not isinstance(entry, dict)):
            raise ValueError("Invalid MCP server name")
        tools = entry.get("tools")
        if (not isinstance(tools, list) or not 1 <= len(tools) <= 128 or
                not all(isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", t) for t in tools)
                or len(set(tools)) != len(tools)):
            raise ValueError("Invalid MCP tool list")
        if entry.get("transport") == "stdio":
            if (set(entry) - {"transport", "tools", "command", "args", "env", "cwd"}
                    or not PureWindowsPath(entry.get("command", "")).is_absolute()
                    or not isinstance(entry.get("args", []), list)
                    or not all(isinstance(v, str) for v in entry.get("args", []))):
                raise ValueError("Invalid project stdio server")
        elif entry.get("transport") == "streamable-http":
            url = urlsplit(entry.get("url", ""))
            if (set(entry) - {"transport", "tools", "url", "headers"} or not url.hostname
                    or url.username is not None or url.password is not None or url.fragment
                    or (url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")))):
                raise ValueError("Invalid project MCP endpoint")
        else:
            raise ValueError("Unknown MCP transport")
        for key in ("env", "headers"):
            values = entry.get(key, {})
            if not isinstance(values, dict) or any(not isinstance(v, str) for v in values.values()):
                raise ValueError("Invalid MCP environment or headers")
    return servers


def catalog(servers):
    return {DESKTOP: [DESKTOP_TOOL], **{name: entry["tools"] for name, entry in servers.items()}}


def mcp_selection(value, servers):
    known = catalog(servers)
    if not isinstance(value, dict):
        raise ValueError("Invalid MCP selection")
    selected = {}
    for name, tools in value.items():
        if (name not in known or not isinstance(tools, list) or len(tools) > 128
                or any(tool not in known[name] for tool in tools)):
            raise ValueError("Unknown MCP server or tool")
        if tools:
            selected[name] = tuple(dict.fromkeys(tools))
    return selected


def mcp_clients(selected, servers, desktop_tool):
    entries, names = [], []
    for name, tools in selected.items():
        if name == DESKTOP:
            if not desktop_tool:
                continue
            config = dict(desktop_tool)
        else:
            config = {k: v for k, v in servers[name].items() if k != "tools"}
        config.update(serverName=name, toolLoading="eager", expandTemplates=False, failOnStartupError=True)
        entries.append({"id": "studio-mcp-" + str(len(entries)), "name": "@deepseek-ai/dsh-mcp-client", "config": config})
        names.extend(tool_name(name, t) for t in tools)
    return entries, names
