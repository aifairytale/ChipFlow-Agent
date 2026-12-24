"""Inspect the services started by this checkout. Run only under WSL."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from native_policy import load_rules

HERE = Path(__file__).resolve().parent
AGENTS = Path("/opt/ai-local/coze-studio-0.5.1/chipflow/agents")


def process(marker, script):
    if not marker.is_file():
        return None
    data = json.loads(marker.read_text())
    pid = data["pid"]
    if type(pid) is not int or pid < 2:
        raise RuntimeError("Invalid runtime marker")
    proc = Path("/proc") / str(pid)
    try:
        args = (proc / "cmdline").read_bytes().decode().split("\0")
    except FileNotFoundError:
        return None
    if str(script) not in args:
        return None
    return proc, args, data


def inspect(settings, stop):
    active = {
        "worker": process(AGENTS / ".desktop.json", HERE / "worker.py"),
        "codex": process(AGENTS / ".codex-local.json", HERE.parent / "codex_a2a.py"),
        "dsh": process(AGENTS / ".dsh-local.json", HERE.parent / "dsh_a2a.py"),
    }
    worker, codex, dsh = active.values()
    if dsh and (dsh[2]["user"], dsh[2]["space"]) != (settings["StudioUser"],settings["Space"]):
        raise RuntimeError("Another Studio account or space is already using DSH")
    if worker and (worker[2]["user"] != settings["StudioUser"] or worker[2]["space"] != settings["Space"]):
        raise RuntimeError("Another Studio account or space is already using this worker")
    if stop:
        for service in active.values():
            if service and any((t / "children").read_text().strip() for t in (service[0] / "task").iterdir()):
                raise RuntimeError("A job is still running. No runtime service was stopped")
        for service in (dsh, codex, worker):
            if service:
                proc, _, _ = service
                os.kill(int(proc.name), signal.SIGTERM)
                for _ in range(100):
                    if not proc.exists():
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("Service still shutting down")
        return dict.fromkeys(active)
    if any(active.values()):
        paths = {k: subprocess.check_output(["wslpath", "-a", settings[k].replace("\\", "/")],
                                           text=True).strip()
                 for k in ("Python", "Node", "Pwsh", "Policy", "EdaCLI") if settings.get(k)}
        for key, service in active.items():
            if not service:
                continue
            args = service[1]
            for flag, name in (("--native-python" if key == "worker" else "--python-win", "Python"),
                               ("--node", "Node"), ("--powershell", "Pwsh"), ("--policy", "Policy"),
                               ("--eda-cli", "EdaCLI")):
                if key=="dsh" and name=="Node":
                    continue  # DSH uses the project's own Node installation
                actual = args[args.index(flag) + 1] if flag in args else None
                if actual != paths.get(name):
                    raise RuntimeError(f"Active {key} has different {name}. Stop idle services before switching")
        if worker:
            if worker[2]["rules"] != load_rules(paths["Policy"]):
                raise RuntimeError("Runtime policy changed. Restart the idle services")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(4)
                sock.connect(str(AGENTS / ".skills.sock"))
                sock.sendall(b'{"operation":"ping"}' + b"\n")
                if not json.loads(sock.makefile("rb").readline(1024)).get("ok"):
                    raise RuntimeError("Skills worker not ready")
        for entry, port in ((codex,19094),(dsh,19095)):
            if not entry:
                continue
            gateway = subprocess.check_output(["docker", "inspect", "coze-server", "--format",
                                              "{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}"],
                                              text=True).strip()
            if entry[2]["origin"] != f"http://{gateway}:{port}":
                raise RuntimeError("The Docker gateway changed. Restart the idle services")
            with socket.create_connection((gateway, port), timeout=3):
                pass
    return {key: entry[2]["pid"] if entry else None for key, entry in active.items()}


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(json.load(sys.stdin), "--stop" in sys.argv)))
    except (ValueError, OSError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
