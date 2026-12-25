"""WSL transport for one Windows worker process per invocation."""
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import threading
import time

from native_policy import check_scope, load_rules, validate_entry


def windows(path):
    return subprocess.check_output(["wslpath", "-w", str(path.resolve())], text=True).strip()


def publish(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


class Desktop:
    def __init__(self, args):
        self.user, self.space = args.eda_user, args.space
        if not (self.space and self.space.isdigit() and self.user and self.user.isdigit()
                and args.native_python.is_file() and args.node.is_file()):
            raise ValueError("Set Windows Python, Node, Studio user and space")
        self.has_eda = bool(args.eda_cli)
        self.policy = load_rules(args.policy)
        self.config = dict(user=self.user, space=self.space, rules=self.policy, pid=os.getpid())
        self.command = [str(args.native_python), "-I", "-B", windows(Path(__file__).with_name("windows_runtime.py")),
                        "--node", windows(args.node), "--policy", windows(args.policy)]
        self.cwd = args.native_python.parent
        if args.powershell:
            self.command.extend(["--powershell", windows(args.powershell)])
        if args.eda_cli:
            self.command.extend(["--eda", windows(args.eda_cli)])

    def invoke_cli(self, req):
        # Only called by the trusted controller, after stripping caller-provided grants.
        check_scope(req, self.user, self.space)
        packet = json.dumps({"operation": "plugin_cli", "request": req}, ensure_ascii=False).encode() + b"\n"
        proc = subprocess.run(self.command, cwd=self.cwd, input=packet, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=1260)
        if proc.returncode or not 0 < len(proc.stdout) <= 12 << 20:
            raise RuntimeError("本机 CLI 执行器未返回有效回执")
        return json.loads(proc.stdout)

    def invoke(self, req, conn):
        check_scope(req, self.user, self.space)
        if req["operation"] == "native":
            validate_entry(req, self.policy)
        elif req["operation"] == "eprj3":
            from eprj3 import check_request
            check_request(req, self.policy)
        elif req["operation"] != "native_probe":
            raise ValueError("Unknown desktop operation")
        with subprocess.Popen(self.command, cwd=self.cwd, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                result = []
                def receive():
                    result.append(proc.stdout.readline((12 << 20) + 1))
                reader = threading.Thread(target=receive, daemon=True)
                reader.start()
                proc.stdin.write(json.dumps(req, ensure_ascii=False).encode("utf8") + b"\n")
                proc.stdin.flush()
                deadline = time.monotonic() + 625
                while reader.is_alive():
                    if time.monotonic() >= deadline:
                        raise ValueError("本机任务超时")
                    if select.select([conn], [], [], .2)[0] and not conn.recv(1, socket.MSG_PEEK):
                        raise ValueError("节点已取消")
                if not result or not result[0].endswith(b"\n"):
                    raise ValueError("本机未返回有效结果，请检查 Windows 运行环境")
                return json.loads(result[0])
            finally:
                # Closing the private pipe cancels the Windows child tree.
                proc.stdin.close()
                try:
                    proc.wait(15)
                except subprocess.TimeoutExpired:
                    proc.kill()
