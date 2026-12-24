"""DSH permission presets and node-selected reasoning. No user-supplied profile paths."""
import json
from dataclasses import dataclass, field

from dsh_access import DESKTOP, DESKTOP_TOOL, catalog, mcp_clients, mcp_selection, project_servers, windows_root

DEFAULT = "coze-mini"
DEFAULT_EFFORT = "low"
SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
APPROVALS = ("never", "ask")
EFFORTS = ("off", "low", "high", "max")
MESSAGES_BASE = "http://127.0.0.1:19096"
PROFILES = {
    DEFAULT: {
        "name": "mini",
        "description": "只读 · 可查看文件和图片，不能写入文件。",
        "sandbox": "read-only",
    },
    "coze-standard": {
        "name": "标准",
        "description": "工作区读写 · 可修改任务工作区和本次产物目录中的文件。",
        "sandbox": "workspace-write",
    },
    "coze-full": {
        "name": "完全权限",
        "description": "完全访问 · 可用当前 Windows 账号修改工作区外的文件，仅用于可信任务。",
        "sandbox": "danger-full-access",
    },
    "coze-custom": {
        "name": "自定义",
        "description": "按节点配置文件系统、终端、技能、MCP 服务和智能体。",
    },
}


def capabilities():
    return {"defaultProfile": DEFAULT, "dshEfforts": list(EFFORTS),
            "dshMcp": [{"id": server, "tools": tools} for server, tools in catalog(project_servers()).items()],
            "profiles": [{"id": name, "name": spec["name"], "description": spec["description"]}
                         for name, spec in PROFILES.items()]}


BASE = frozenset(("read", "read_image", "glob", "grep", "skill", "todo_write"))
WRITES = frozenset(("write", "edit", "apply_patch"))
CONTROL = frozenset(("send_message", "wait_agent", "list_agents", "interrupt_agent"))
TEAM = frozenset(("team_task_create", "team_task_list", "team_task_get", "team_task_update"))
JOBS = frozenset(("job_list", "job_output", "job_kill"))
TOOLS = BASE | WRITES | CONTROL | TEAM | JOBS | {"pwsh", "subagent", "subagent_fork", "workflow"}
FLAGS = {"disableTools", "nativeRun", "skillScripts", "enableRunInBackground", "promoteOnTimeout"}
BOUNDS = {"maxDepth": (1, 16), "maxActiveSubagents": (8, 64), "maxConcurrentJobsPerOwner": (10, 64)}


@dataclass(frozen=True)
class Policy:
    sandbox: str
    approval: str
    names: frozenset
    blocked: bool = False
    scripts: bool = False
    roots: tuple = ()
    mcp: dict = field(default_factory=dict)
    background: bool = False
    promote: bool = False
    max_active: int = 8
    depth: int = 1
    max_jobs: int = 10

    @property
    def write(self):
        return self.sandbox != "read-only" and not self.blocked

    @property
    def terminal(self):
        return "pwsh" in self.names

    @property
    def native_tools(self):
        return DESKTOP_TOOL in self.mcp.get(DESKTOP, ())


def permissions(name, custom=None, *, servers=None):
    if not isinstance(name, str) or name not in PROFILES:
        raise ValueError("Unknown DSH profile")
    if name != "coze-custom":
        if custom is not None:
            raise ValueError("Cannot override a DSH preset")
        custom = {"sandbox": PROFILES[name]["sandbox"]}
    if not isinstance(custom, dict) or custom.get("approval", "never") not in APPROVALS:
        raise ValueError("Invalid DSH permissions")
    # Honor existing scopes, but never prompt or grant unattended escalations.
    approval = "never"
    if any(type(custom[k]) is not bool for k in FLAGS & custom.keys()):
        raise ValueError("Expected permission flags")
    fields = set(custom) - {"approval", "disableTools"}
    # Do not infer a grant from a partially migrated or invalid graph.
    if fields == {"write", "terminal", "eda"} and all(type(custom[k]) is bool for k in fields):
        mode = "workspace-write" if custom["write"] else "read-only"
        terminal, native = custom["terminal"], custom["eda"]
        if not custom["write"] and (terminal or native):
            raise ValueError("Invalid legacy permissions")
    elif custom.get("sandbox") in SANDBOXES:
        mode = custom["sandbox"]
        terminal = native = mode != "read-only"
    else:
        raise ValueError("Invalid DSH sandbox")
    writable = mode != "read-only"
    if "allow" not in custom:
        if "sandbox" in fields and fields != {"sandbox"}:
            raise ValueError("Incomplete custom permissions")
        names = BASE | (WRITES if writable else set()) | ({"pwsh"} if terminal else set())
        selected = {DESKTOP: (DESKTOP_TOOL,)} if native else {}
        scripts = native
    else:
        if fields - FLAGS - BOUNDS.keys() - {"sandbox", "allow", "additionalWritableRoots", "mcp"}:
            raise ValueError("Unknown permission")
        raw = custom["allow"]
        if (not isinstance(raw, list) or len(raw) > len(TOOLS)
                or any(not isinstance(t, str) or t not in TOOLS for t in raw)):
            raise ValueError("Unknown DSH tool")
        names = frozenset(raw) - (set() if writable else WRITES)
        if "subagent" not in names:
            names -= CONTROL | TEAM | {"subagent_fork", "workflow"}
        selected = {}
        if not custom.get("disableTools") and "mcp" in custom:
            selected = mcp_selection(custom["mcp"], project_servers() if servers is None else servers)
        if not (writable and "skill" in names and custom.get("nativeRun")):
            selected.pop(DESKTOP, None)
        scripts = writable and "skill" in names and custom.get("skillScripts", False)
    roots = custom.get("additionalWritableRoots", [])
    if not isinstance(roots, list) or len(roots) > 16 or (roots and mode != "workspace-write"):
        raise ValueError("Invalid writable roots")
    paths = {windows_root(path).casefold(): path for path in roots}
    for key, (_, limit) in BOUNDS.items():
        if key in custom and (type(custom[key]) is not int or not 1 <= custom[key] <= limit):
            raise ValueError("Invalid agent or job limit")
    if custom.get("disableTools"):
        return Policy("read-only", "never", frozenset(), blocked=True)
    background = bool(JOBS & names) and custom.get("enableRunInBackground", False)
    return Policy(mode, approval, names, scripts=scripts, roots=tuple(paths.values()), mcp=selected,
                  background=background, promote=background and custom.get("promoteOnTimeout", False),
                  max_active=custom.get("maxActiveSubagents", 8), depth=custom.get("maxDepth", 1),
                  max_jobs=custom.get("maxConcurrentJobsPerOwner", 10))


def create_profile(home, name, model, eda_tool=None, *, custom=None, effort=DEFAULT_EFFORT, system_prompt="", allow_web=False):
    """Materialize trusted SDK bundle patches, separately for each task."""
    servers = project_servers() if custom and isinstance(custom, dict) and custom.get('mcp') and not custom.get('disableTools') else {}
    allowed = permissions(name, custom, servers=servers)
    if type(allow_web) is not bool or effort not in EFFORTS or not isinstance(system_prompt, str) or len(system_prompt.encode()) > 65536:
        raise ValueError("Invalid DSH settings")
    if eda_tool and not allowed.native_tools:
        raise ValueError("Native tools unavailable for this task")
    path = home / ".dsh" / "profiles" / name
    path.mkdir(parents=True, exist_ok=False)
    manifest = {"name": "dsh-profile-" + name, "private": True, "dependencies": {},
                "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-headless"]}}}
    names = allowed.names
    web = allow_web and not allowed.blocked
    clients, mcp_names = mcp_clients(allowed.mcp, servers, eda_tool)
    exposed = sorted(names) + (["web_fetch", "web_search"] if web else []) + mcp_names
    entry = {"id": model, "inputModalities": ["text", "image"] if "flash" in model else ["text"],
             "contextWindow": 1048576}
    patch = [
        {"id": "agent-default-model", "config": {"provider": "deepseek-official", "model": model}},
        {"id": "llm-deepseek", "config": {"models": [entry], "reasoningEffort": effort,
                                          "thinking": "disabled" if effort == "off" else "enabled"}},
        {"id": "system-prompt", "config": {"personaPrefix": system_prompt}},
        {"id": "tool-registry-native", "config": {"allow": exposed}},
        {"id": "tool-fs", "config": {"read": "read" in names, "readImage": "read_image" in names,
                                     "write": "write" in names, "edit": "edit" in names,
                                     "applyPatch": "apply_patch" in names}},
        {"id": "jobs", "config": {"maxConcurrentJobsPerOwner": allowed.max_jobs}},
        {"id": "subagent", "config": {"maxActiveSubagents": allowed.max_active, "maxDepth": allowed.depth}},
        {"id": "agent-team", "config": {"defaultEnabled": bool(TEAM & names)}},
        {"id": "workflow-ptc", "config": {"maxConcurrentAgents": allowed.max_active}},
        {"id": "web-search-deepseek", "config": {"baseURL": MESSAGES_BASE + "/v1",
                                                 "model": model, "apiKeyEnv": "DEEPSEEK_API_KEY"}},
    ]
    # Keep matching guidance and autonomous tool producers out of disabled sessions.
    def feature(plugin, enabled, **config):
        if not enabled:
            patch.append({"id": plugin, "disabled": True})
        elif config:
            patch.append({"id": plugin, "config": config})

    for plugin in ("session-log-deepseek", "session-title-llm", "upstream-skills",
                   "agent-instructions", "tool-goal", "tool-bash"):
        feature(plugin, False)
    feature("tool-web", web)
    feature("tool-pwsh", allowed.terminal, enableRunInBackground=allowed.background, promoteOnTimeout=allowed.promote)
    feature("tool-fs-search", names & {"glob", "grep"})
    feature("tool-skill", "skill" in names)
    feature("skill-filesystem", "skill" in names)
    feature("tool-todo", "todo_write" in names)
    feature("tool-jobs", JOBS & names)
    feature("tool-subagent", "subagent" in names)
    feature("tool-subagent-fork", "subagent_fork" in names)
    feature("tool-subagent-control", CONTROL & names, interrupt="interrupt_agent" in names)
    feature("tool-agent-team", TEAM & names)
    feature("tool-workflow", "workflow" in names, enableRunInBackground=allowed.background)
    if clients:
        patch.append({"insert": clients})
    for file, obj in (("package.json", manifest), ("cordis.yml", []), ("cordis.patch.yml", patch)):
        (path / file).write_text(json.dumps(obj, indent=2), encoding="utf-8")
    return path
