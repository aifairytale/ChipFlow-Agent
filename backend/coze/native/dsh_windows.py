"""Private Windows DSH runner. Called only by the local authenticated A2A service."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# In isolated (-I) mode import only siblings from the trusted installation.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from dsh_access import physical_root
from dsh_profiles import DEFAULT_EFFORT, MESSAGES_BASE, create_profile, permissions
from install_dsh import DSH, NODE, cli, windows_env

RUNTIME = HERE.parents[2] / ".runtime"


def attach_job():
    """Closing this process also terminates its Windows child process tree."""
    class Limits(ctypes.Structure):
        _fields_ = [("ProcessTime", ctypes.c_longlong), ("JobTime", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinWorkingSet", ctypes.c_size_t),
                    ("MaxWorkingSet", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD), ("IO", ctypes.c_ulonglong * 6),
                    ("Memory", ctypes.c_size_t * 4)]

    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateJobObjectW.restype = wintypes.HANDLE
    dll.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    dll.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job = dll.CreateJobObjectW(None, None)
    limits = Limits()
    limits.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not dll.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not dll.AssignProcessToJobObject(job, -1):
        raise ctypes.WinError(ctypes.get_last_error())
    # Non-inheritable handle belongs to this process for its entire lifetime.


def eda_config(workspace):
    """Only the trusted stdio adapter needs desktop paths to find the running EDA client."""
    job = workspace.parent / "bridge" / "job.json"
    if not job.is_file():
        return None
    keys = ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH",
            "USERNAME", "COMPUTERNAME", "USERDOMAIN", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE",
            "COMSPEC", "PATHEXT", "OS", "TMP", "TEMP")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    return dict(serverName="chipflow_eda", transport="stdio", command=sys.executable,
                args=["-I", "-B", "-X", "utf8", str(HERE / "runtime/codex_eda.py"), str(job)],
                cwd=str(job.parent), env=env, startupTimeoutMs=20000, toolCallTimeoutMs=540000,
                failOnStartupError=True)


def execution_flags(name, policy, output):
    flags = ["--profile", name, "--permission-mode", policy.sandbox, "--approval-policy", policy.approval]
    if policy.sandbox == "workspace-write":
        flags.extend(["--add-dir", str(output)])
        for path in policy.roots:
            flags.extend(["--add-dir", physical_root(path)])
    return flags


def execute(req):
    config = json.loads((RUNTIME / "dsh.json").read_text(encoding="utf-8-sig"))
    root = Path(config["root"]).resolve(strict=True)
    workspace = Path.cwd().resolve(strict=True)
    if (config["version"], config["node"]) != (DSH, NODE) or workspace.parent.parent != root / "jobs" or workspace.name != "work":
        raise ValueError("unexpected runtime")
    ticket = req["ticket"]
    if not re.fullmatch("[a-f0-9]{32}", ticket) or not re.fullmatch("[a-f0-9]{32}", req["task"]):
        raise ValueError("invalid job")
    name = req["profile"]
    custom = req.get("permissions")
    policy = permissions(name, custom)
    mode = policy.sandbox
    model = req["model"]
    if not re.fullmatch("deepseek-[a-z0-9-]{1,63}", model):
        raise ValueError("invalid model")
    home = workspace.parent / "home"
    env = windows_env(root, home)
    tool = eda_config(workspace) if policy.native_tools and req.get("native") else None
    create_profile(home, name, model, tool, custom=custom, effort=req.get("effort", DEFAULT_EFFORT),
                   system_prompt=req.get("systemPrompt", ""), allow_web=req.get("allowWeb", False))
    env.update(DEEPSEEK_API_KEY=ticket, DEEPSEEK_BASE_URL=MESSAGES_BASE, DSH_PERMISSION_MODE=mode)
    output = root / "outputs" / req["task"]
    flags = execution_flags(name, policy, output)
    if policy.terminal and req.get("pwsh"):
        env["PATH"] += os.pathsep + str(Path(req["pwsh"]).parent)
    if mode != "read-only":
        output.mkdir(parents=True, exist_ok=False)
        env.update(CHIPFLOW_OUTPUT=str(output), CHIPFLOW_NODE=str(root / "node/node.exe"))
        env["PATH"] += os.pathsep + str(Path(sys.executable).parent)
        if req.get("native"):
            env["NODE_PATH"] = str(RUNTIME / "native-modules/node_modules")
    result = subprocess.run([*cli(root), *flags, "-"], env=env, cwd=workspace,
                            input=req["prompt"].encode("utf-8"), capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=575)
    if result.returncode:
        code = re.search(rb"(?m)^dsh: ([A-Z0-9_]{1,48}):", result.stderr)
        # Never emit model reasoning, raw errors, environment or the task credential.
        print(code[1].decode("ascii") if code else "CLI_FAILED", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(result.stdout.replace(ticket.encode(), b"[redacted]"))
    return 0


if __name__ == "__main__":
    try:
        attach_job()
        sys.exit(execute(json.load(sys.stdin.buffer)))
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
