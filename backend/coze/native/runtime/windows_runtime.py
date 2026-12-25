"""One Windows-native invocation, launched by the private WSL dispatcher.

No TCP listener, shell, API credentials or process parameters from a model.
The operator selects the interpreters, policy and CLI when starting Studio.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner
from native_policy import CLI_NAME, load_rules, portable, validate_entry

MODULES = HERE.parents[3] / ".runtime" / "native-modules" / "node_modules"
TIMEOUT = 600
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def environment(node, eda, tmp):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "HOMEDRIVE", "HOMEPATH",
        "COMSPEC", "PATHEXT", "OS", "USERNAME", "COMPUTERNAME", "USERDOMAIN", "SYSTEMDRIVE"}}
    system = Path(os.environ["SystemRoot"]) / "System32"
    paths = [node.parent, Path(sys.executable).parent, system, system / "WindowsPowerShell/v1.0"]
    if eda:
        paths.append(eda.parent)
        env["LCEDA_PRO_CLI"] = env["EASYEDA_PRO_CLI"] = str(eda)
    env.update(PATH=os.pathsep.join(map(str, paths)), TEMP=str(tmp), TMP=str(tmp),
               NODE_PATH=str(MODULES), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               SKILL_DIR=str(runner.ROOT), SKILL_INPUT_DIR=str(runner.ROOT / "inputs"),
               SKILL_OUTPUT_DIR=str(runner.ROOT / "outputs"))
    return env


def probe(node, eda):
    packages = {}
    for path in sorted(MODULES.glob("*/package.json")):
        packages[path.parent.name] = json.loads(path.read_text(encoding="utf8"))["version"]
    version = subprocess.check_output([node, "--version"], text=True, timeout=8,
                                      creationflags=HIDDEN).strip()
    return dict(runtime="windows", node=version, python=sys.version.split()[0], npm=packages,
                eda=bool(eda and eda.is_file()), timeout=TIMEOUT)


def command(req, node, eda, powershell):
    script = req["script"]
    if script == CLI_NAME:
        if not eda:
            raise ValueError("本机未配置 EDA CLI")
        return [str(eda)]
    path = runner.local(script)
    if not path.is_file():
        raise ValueError("技能包中没有该脚本")
    if script.endswith(".ps1"):
        exe = powershell or Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        return [str(exe), "-NoProfile", "-NonInteractive", "-File", str(path)]
    cmd = runner.relative_script(script)
    if cmd[0] == "node":
        return [str(node), "--", str(path)]
    return [sys.executable, "-X", "utf8", "-B", str(path)]


def cli_error(args, data):
    """Successful transport does not imply that the file or client is valid."""
    if "--help" in args:
        return ""
    try:
        response = json.loads(data)
        if not isinstance(response, dict) or response.get("ok") is not True:
            return "EDA CLI 报告请求失败，详情见标准输出"
        value = response.get("value")
        if args[:2] == ["format", "validate"]:
            if not isinstance(value, dict) or value.get("ok") is not True:
                return "EDA 客户端格式校验未通过，详情见 value.summary 和 value.problems"
        if args == ["doctor"]:
            if not isinstance(value, dict) or value.get("connected") is not True:
                return "EDA 客户端未连接"
            if value.get("versionMatch") is False:
                return "EDA 客户端与 CLI 版本不匹配"
    except (ValueError, UnicodeError):
        return "无法读取 EDA CLI 的 JSON 结果"
    return ""


def check_design(data):
    # These become directory names, project indexes or library keys in EPRJ3.
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, str) and key in {"name", "id", "schematic", "sheet", "pcb", "symbol", "footprint"}:
                if "/" in portable(value):
                    raise ValueError("工程及器件名称不得包含路径")
            check_design(value)
    elif isinstance(data, list):
        for entry in data:
            check_design(entry)


@contextlib.contextmanager
def desktop_access(enabled, cancel):
    """Serialize any two client operations, including Codex and Studio processes."""
    if not enabled or os.name != "nt":
        yield
        return
    import msvcrt
    path = MODULES.parents[1] / "eda-client.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0)
        deadline = time.monotonic() + TIMEOUT
        while True:
            if cancel is not None and cancel.is_set():
                raise ValueError("已取消等待客户端")
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise ValueError("EDA 客户端繁忙") from exc
                time.sleep(.1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def run(req, node, eda, rules, cancel=None, powershell=None):
    if req.get("operation") == "eprj3":
        import eprj3
        rule = eprj3.check_request(req, rules)
        req = eprj3.prepare(req, rule, eda)
    else:
        rule = validate_entry(req, rules)
    if not rule.get("eda"):
        eda = None
    deadline = time.monotonic() + TIMEOUT
    with desktop_access(bool(eda), cancel):
        if cancel is not None and cancel.is_set():
            raise ValueError("节点已取消")
        return invoke(req, node, eda, cancel, powershell, deadline)


def invoke(req, node, eda, cancel, powershell, deadline):
    args = req.get("args") or []
    if req["script"] == CLI_NAME:
        # Never load modules or DLLs from an input package as part of a native CLI call.
        if req.get("outputs"):
            raise ValueError("CLI 查询仅返回标准输出")
    old = Path.cwd()
    # Electron helper processes can briefly retain a handle to an empty cwd.
    with tempfile.TemporaryDirectory(prefix="chipflow-", ignore_cleanup_errors=True) as folder, contextlib.ExitStack() as cleanup:
        cleanup.callback(os.chdir, old)
        root = Path(folder)
        runner.ROOT = root / "skill"
        runner.unpack_files(req)
        env = environment(node, eda, root)
        if req["script"] == "scripts/build.js":
            for i, flag in enumerate(args):
                if flag.startswith("--design=") or flag == "--design":
                    file = flag[9:] if flag != "--design" else (args[i+1] if i+1 < len(args) else "")
                    check_design(json.loads(runner.local(file).read_text(encoding="utf-8-sig")))
        cmd = command(req, node, eda, powershell) + args
        if len(subprocess.list2cmdline(cmd).encode("utf-16-le")) > 65000:
            raise ValueError("Windows 参数过长，请用 inputs 传递文件")
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            with subprocess.Popen(cmd, env=env, cwd=runner.ROOT, stdin=subprocess.PIPE,
                                  stdout=out, stderr=err, creationflags=HIDDEN) as proc:
                def stop():
                    if proc.poll() is None:
                        subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                                        "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                                       creationflags=HIDDEN, timeout=10)
                        if proc.poll() is None:
                            proc.kill()
                if cancel is not None:
                    def watch():
                        cancel.wait()
                        if proc.poll() is None:
                            stop()
                    threading.Thread(target=watch, daemon=True).start()
                timeout = False
                try:
                    proc.communicate((req.get("stdin") or "").encode("utf8"), timeout=max(.01, deadline-time.monotonic()))
                except subprocess.TimeoutExpired:
                    timeout = True
                    stop()
                finally:
                    if proc.poll() is None:
                        proc.kill()
            def log(stream):
                stream.seek(0)
                data = stream.read(runner.MAX_LOG + 1)
                return data[:runner.MAX_LOG].decode("utf-8", "replace") + ("\n…[truncated]" if len(data) > runner.MAX_LOG else "")
            result = dict(exit_code=124 if timeout else proc.returncode, stdout=log(out),
                          stderr="本机执行超时" if timeout else log(err), files=[])
            if req.get("operation") == "eprj3":
                import eprj3
                return eprj3.finish(req, result, out, eda)
            if req["script"] == CLI_NAME and result["exit_code"] == 0:
                out.seek(0)
                detail = cli_error(args, out.read(4 << 20))
                if detail:
                    result.update(exit_code=1, stderr=detail + "\n" + result["stderr"])
        if result["exit_code"] == 0:
            runner.collect(req, result)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--eda", type=Path)
    parser.add_argument("--powershell", type=Path)
    parser.add_argument("--policy", type=Path, required=True)
    opt = parser.parse_args()
    req = json.loads(sys.stdin.buffer.readline(25 << 20))
    if req.get("operation") == "plugin_cli":
        from cli_windows import Editor, redact
        try:
            with desktop_access(True, None):
                return Editor(req["request"], opt.eda, opt.powershell).execute()
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            op = req["request"]["operation"]
            state = "unknown" if op in ("cli_open", "cli_invoke") else "failed"
            return dict(ok=False, error=redact(str(exc)[:300]) if isinstance(exc, ValueError) else type(exc).__name__,
                        execution_state=state)
    if req.get("operation") == "native_probe":
        return probe(opt.node, opt.eda)
    if req.get("operation") not in ("native", "eprj3"):
        raise ValueError("Invalid operation")
    cancel = threading.Event()
    def disconnected():
        # The parent holds stdin open until the result arrives or the node cancels.
        try:
            os.read(0, 1)
        finally:
            cancel.set()
    threading.Thread(target=disconnected, daemon=True).start()
    return run(req, opt.node, opt.eda, load_rules(opt.policy), cancel, opt.powershell)


if __name__ == "__main__":
    try:
        answer = main()
    except Exception as exc:
        answer = {"error": str(exc)[:600] or type(exc).__name__}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()
