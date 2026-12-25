"""Local dispatcher. A private Unix socket is shared with Coze; Docker access stays on the host."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socketserver
import subprocess
import tempfile
import threading
import time

from desktop import Desktop, publish
from cli_jobs import CLIJobs
from cli_contract import TOOLS

IMAGE = "chipflow/skills:1"
MAX_INPUT = 25 << 20
MAX_OUTPUT = 12 << 20
DOCKER = "/usr/bin/docker"
SLOTS = threading.BoundedSemaphore(2)
EDA_SLOT = threading.Lock()


def sandbox(packet):
    """Use only fixed docker options. Never interpret request fields as Docker arguments."""
    name = "chipflow-run-" + secrets.token_hex(12)
    cmd = [DOCKER, "run", "--pull=never", "--rm", "-i", "--name", name,
           "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--user=65534:65534", "--memory=384m", "--memory-swap=384m", "--cpus=1",
           "--pids-limit=64", "--ulimit=nofile=256:256", "--ulimit=fsize=16777216:16777216",
           "--ulimit=core=0:0", "--log-driver=none", "--ipc=none",
           "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777",
           "--tmpfs=/work:rw,noexec,nosuid,nodev,size=128m,uid=65534,gid=65534,mode=0700", IMAGE]
    with SLOTS:
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                # Bound the response even if a misbehaving container bypasses the inner log collector.
                chunks = bytearray()
                def drain():
                    while True:
                        block = proc.stdout.read(65536)
                        if not block:
                            return
                        chunks.extend(block)
                        if len(chunks) > MAX_OUTPUT:
                            proc.kill()
                            return
                reader = threading.Thread(target=drain, daemon=True)
                reader.start()
                def write():
                    try:
                        with proc.stdin as dst:
                            dst.write(packet)
                    except BrokenPipeError:
                        pass
                writer = threading.Thread(target=write, daemon=True)
                writer.start()
                if proc.wait(timeout=42) != 0:
                    raise RuntimeError("Isolated container failed or exceeded memory/output limits")
                reader.join(2)
                writer.join(2)
                if reader.is_alive() or len(chunks) > MAX_OUTPUT:
                    raise RuntimeError("Container output limit")
                return json.loads(chunks)
            finally:
                if proc.poll() is None or proc.returncode:
                    if proc.poll() is None:
                        proc.kill()
                    subprocess.run([DOCKER, "rm", "-f", name], timeout=10, capture_output=True)


def cli_run(binary, *argv):
    # WSL requires a Windows-backed current directory. No shell or arbitrary command string.
    proc = subprocess.run([str(binary), *argv], cwd=binary.parent, timeout=20,
                          capture_output=True, stdin=subprocess.DEVNULL)
    if len(proc.stdout) > 2 << 20:
        raise ValueError("Choose a narrower documentation query")
    return proc.stdout.decode("utf-8", errors="replace").strip()


def eda(req, binary, temp, owner):
    if not binary or not owner or req.get("user") != owner:
        raise ValueError("本机 EDA 工具未向当前用户授权")
    op = req["operation"]
    payload = req.get("body") or {}
    with EDA_SLOT:
        if op == "eda_status":
            version = cli_run(binary, "--help").splitlines()[0]
            status = json.loads(cli_run(binary, "doctor"))
            value = status.get("value") or {}
            return {"ok": bool(status.get("ok")), "version": version,
                    "connected": bool(value.get("connected")), "version_match": bool(value.get("versionMatch"))}
        if op == "eda_docs":
            scope = payload.get("scope")
            keyword = str(payload.get("keyword", "")).strip()
            if scope not in ("api", "format") or not re.fullmatch(r"[\w. ]{1,80}", keyword):
                raise ValueError("文档范围仅 api 或 format，关键词最多 80 字")
            result = json.loads(cli_run(binary, "doc", scope, "--search", keyword))
            value = result.get("value") or {}
            return {"ok": bool(result.get("ok")), "total": value.get("total", 0),
                    "result": json.dumps(value.get("matches", [])[:12], ensure_ascii=False)[:8000]}
        if op == "eda_validate":
            source = payload.get("source", "")
            if not isinstance(source, str) or not 0 < len(source.encode()) <= 512 * 1024 or "\0" in source:
                raise ValueError("请提供不超过 512 KB 的源码文本")
            with tempfile.TemporaryDirectory(dir=temp, prefix="cf-eda-") as tmp:
                file = Path(tmp) / "source.txt"
                file.write_text(source, encoding="utf8")
                win = subprocess.check_output(["wslpath", "-w", str(file)], text=True).strip()
                data = json.loads(cli_run(binary, "format", "validate", "--file", win, "--max-problems", "10"))
                # The CLI envelope reports transport success. The inner result is the verdict.
                report = data.get("value") or data.get("error") or {}
                valid = data.get("ok") is True and isinstance(report, dict) and report.get("ok") is True
                text = json.dumps(report, ensure_ascii=False)
                return {"ok": valid, "result": text.replace(win.replace("\\", "\\\\"), "source.txt")[:12000]}
    raise ValueError("未知 EDA 操作")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        started = time.monotonic()
        op = "unknown"
        try:
            raw = self.rfile.readline(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT or not raw.endswith(b"\n"):
                raise ValueError("request too large")
            req = json.loads(raw)
            op = req["operation"]
            if op == "sandbox":
                answer = sandbox(raw)
            elif op in ("native", "native_probe", "eprj3"):
                if not self.server.desktop:
                    raise ValueError("未启用 Windows 本机运行环境")
                with EDA_SLOT:
                    answer = self.server.desktop.invoke(req, self.connection)
            elif isinstance(op, str) and op.startswith("cli_"):
                if not self.server.cli:
                    raise ValueError("未启用本机 CLI 插件")
                answer = self.server.cli.handle(req)
            elif op == "ping":
                answer = dict(ok=True, runtime=IMAGE)
            else:
                answer = eda(req, self.server.binary, self.server.temp, self.server.owner)
            if not isinstance(answer, dict):
                raise ValueError("invalid result")
        except subprocess.TimeoutExpired:
            answer = {"error": "执行超时"}
        except (KeyError, ValueError, RuntimeError) as exc:
            answer = {"error": str(exc)[:300]}
        except Exception as exc:
            answer = {"error": "本机执行失败 " + type(exc).__name__}
        print(str(op)[:24] if op in TOOLS or op in ("cli_poll", "cli_finish", "sandbox", "native", "native_probe", "eprj3", "eda_status", "eda_docs", "eda_validate", "ping") else "invalid",
              "failed" if answer.get("error") or answer.get("exit_code") else "complete",
              round(time.monotonic()-started, 2), flush=True)
        self.wfile.write(json.dumps(answer, ensure_ascii=False).encode() + b"\n")


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = False
    limit = threading.BoundedSemaphore(6)

    def process_request(self, request, client_address):
        if not self.limit.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.limit.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.limit.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--eda-cli", type=Path)
    parser.add_argument("--eda-user")
    parser.add_argument("--space")
    parser.add_argument("--native-python", type=Path)
    parser.add_argument("--node", type=Path)
    parser.add_argument("--powershell", type=Path)
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("easyeda-policy.json"))
    parser.add_argument("--temp", type=Path)
    args = parser.parse_args()
    if args.eda_cli and not (args.eda_cli.is_file() and args.eda_cli.name in ("lceda-pro.exe", "easyeda-pro.exe")
                            and args.temp and args.temp.is_dir() and args.eda_user and args.eda_user.isdigit()):
        parser.error("Set the exact CLI, Windows temp directory and authorized Studio user ID")
    if not args.directory.is_dir() or args.directory.stat().st_mode & 0o077:
        parser.error("The shared socket directory must be private")
    desktop = Desktop(args) if args.native_python else None
    os.umask(0o077)
    lock = (args.directory / ".skills.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    sock = args.directory / ".skills.sock"
    if sock.is_socket():
        sock.unlink()
    with Server(str(sock), Handler) as server:
        server.binary, server.temp, server.owner = args.eda_cli, args.temp, args.eda_user
        server.desktop = desktop
        server.cli = CLIJobs(desktop, args.directory.parent / "eda-cli", EDA_SLOT) if desktop else None
        manifest = args.directory / ".desktop.json"
        if desktop:
            publish(manifest, desktop.config)
        else:
            manifest.unlink(missing_ok=True)
        def stop(*_):
            threading.Thread(target=server.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, stop)
        try:
            print("Skills ready", os.getpid(), flush=True)
            server.serve_forever()
        finally:
            sock.unlink(missing_ok=True)
            manifest.unlink(missing_ok=True)
            if server.cli:
                server.cli.close()


if __name__ == "__main__":
    main()
