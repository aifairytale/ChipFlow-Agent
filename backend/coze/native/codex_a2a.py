"""A2A 1.0 HTTP+JSON server for the signed-in Windows Codex CLI via WSL interop."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import base64
import codex_skills
import hmac
import json
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CLI = "/mnt/c/Program Files/CodexDesktop/app/resources/codex.exe"
LOCK = threading.Lock()
TASKS = {}
TERMINAL = {"COMPLETED", "CANCELED", "FAILED"}
POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="codex")
EXTENSION = "https://chipflow.local/a2a/model-options/v1"
EFFORTS = {"none","minimal","low","medium","high","xhigh","max","ultra"}


def capabilities(path):
    """Offer only models listed by this CLI installation. No user config or secrets."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["models"]
        models = []
        for row in sorted(rows, key=lambda m: m.get("priority", 9999)):
            slug = row["slug"]
            if row.get("visibility") != "list" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", slug):
                continue
            levels = [x["effort"] for x in row.get("supported_reasoning_levels", [])
                      if x.get("effort") in EFFORTS]
            models.append({"id": slug, "efforts": levels})
        return {"models": models, "preferred": models[0]["id"] if models else ""}
    except (ValueError, TypeError, OSError, KeyError, AttributeError):
        return {"models": [], "preferred": ""}


def model_args(msg, caps):
    opts = msg.get("metadata", {}).get(EXTENSION, {})
    if not opts:
        return []
    if not isinstance(opts,dict) or set(opts) - {"model", "effort"} or EXTENSION not in msg.get("extensions", []):
        raise ValueError()
    slug = opts.get("model")
    effort = opts.get("effort", "")
    spec = next((x for x in caps["models"] if x["id"] == slug), None)
    if not spec or not isinstance(effort, str) or (effort and effort not in spec["efforts"]):
        raise ValueError()
    args = ["--model", slug]
    if effort:
        args += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
    return args


class Job:
    def __init__(self):
        self.id = secrets.token_hex(16)
        self.state = "SUBMITTED"
        self.answer = ""
        self.started = time.monotonic()
        self.proc = None

    def wire(self):
        task = dict(id=self.id, contextId=self.id, status={"state": "TASK_STATE_" + self.state})
        if self.answer:
            task["artifacts"] = [dict(artifactId=self.id, name="answer", parts=[dict(text=self.answer)])]
        return task

    def run(self, prompt, images, options, skills=None):
        try:
            if self.state != "CANCELED":
                self.prepare(prompt, images, options, skills)
        except Exception as exc:
            print("Codex preparation error", type(exc).__name__, flush=True)
            with LOCK:
                if self.state != "CANCELED":
                    self.state = "FAILED"

    def prepare(self, prompt, images, options, skills):
        with codex_skills.prepare(skills, WORK, self.id, DIRECTORY, opts.policy, opts.eda_cli,
                                  opts.python_win, opts.node, opts.powershell) as (tmp, prefix, permissions, env):
            paths = []
            for i, (ext, data) in enumerate(images):
                file = Path(tmp) / f"image-{i}.{ext}"
                file.write_bytes(data)
                paths.extend(["--image", subprocess.check_output(["wslpath", "-w", str(file)], text=True).strip()])
            self.execute(prefix + prompt, paths, options, tmp, permissions, env)

    def execute(self, prompt, paths, options, tmp, permissions, env):
        args = [CLI, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                *permissions, "--json", *options, *paths, "-"]
        direct = "danger-full-access" in permissions
        if not direct:
            args[2:2] = ["-c", 'windows.sandbox="elevated"']
        try:
            with LOCK:
                if self.state == "CANCELED":
                    return
                self.proc = subprocess.Popen(args, cwd=tmp, env=env, stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                self.state = "WORKING"
            with self.proc as p:
                try:
                    raw, _ = p.communicate(prompt.encode(), timeout=600)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    raise
            answer = ""
            for line in raw.splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                item = event.get("item", {})
                if direct and event.get("type") == "item.completed" and item.get("type") in ("command_execution", "mcp_tool_call"):
                    print("Codex direct", self.id, item["type"], item.get("exit_code"), flush=True)
                if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                    answer = item["text"]
            with LOCK:
                if self.state != "CANCELED":
                    self.answer = answer if p.returncode == 0 else ""
                    self.state = "COMPLETED" if self.answer else "FAILED"
        except Exception as exc:
            print("Codex execution error", type(exc).__name__, flush=True)
            with LOCK:
                if self.state != "CANCELED":
                    self.state = "FAILED"


class Handler(BaseHTTPRequestHandler):
    # Transport is shared with the independent DSH process. The adapters supply
    # disjoint credentials, capabilities, job directories and launch policies.
    job_type = Job

    def accept(self, msg):
        return model_args(msg, CAPS), codex_skills.consume(msg, DIRECTORY)

    def log_message(self, *args):
        pass

    def reply(self, obj, status=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/a2a+json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def handle_api(self):
        if not hmac.compare_digest(self.headers.get("Authorization","").encode(), self.server.token):
            return self.reply({}, 401)
        if self.command == "GET" and self.path == "/.well-known/agent-card.json":
            return self.reply(self.server.card)
        if self.command == "POST" and self.path == "/message:send":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 42 * 1024 * 1024:
                    return self.reply({}, 413)
                msg = json.loads(self.rfile.read(n))["message"]
                prompt = "\n".join(p["text"] for p in msg["parts"] if "text" in p)
                images = []
                for part in msg["parts"]:
                    if "text" in part:
                        continue
                    ext = {"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[part["mediaType"]]
                    data = base64.b64decode(part["raw"], validate=True)
                    if len(images) >= 6 or len(data) > 5 * 1024 * 1024:
                        raise ValueError()
                    images.append((ext,data))
                if not prompt.strip() or msg["role"] != "ROLE_USER":
                    raise ValueError()
                options, skills = self.accept(msg)
            except (ValueError, TypeError, KeyError, AttributeError):
                return self.reply({}, 400)
            with LOCK:
                if sum(job.state not in TERMINAL for job in TASKS.values()) >= 8:
                    return self.reply({}, 429)
                job = self.job_type()
                TASKS[job.id] = job
                result = job.wire()
            POOL.submit(job.run, prompt, images, options, skills)
            return self.reply({"task":result})
        match = re.fullmatch(r"/tasks/([a-f0-9]{32})(:cancel)?", self.path)
        if not match or (self.command=="POST") != bool(match[2]):
            return self.reply({}, 404)
        with LOCK:
            job = TASKS.get(match[1])
            if not job:
                return self.reply({}, 404)
            if match[2] and job.state not in TERMINAL:
                if job.proc and job.proc.poll() is None:
                    job.proc.kill()
                job.state = "CANCELED"
            result = job.wire()
        return self.reply(result)

    do_GET = do_POST = handle_api


class Service(ThreadingHTTPServer):
    def service_actions(self):
        with LOCK:
            for key, job in list(TASKS.items()):
                if job.state in TERMINAL and time.monotonic() - job.started > 1800:
                    del TASKS[key]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("host")
    parser.add_argument("secret", type=Path)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--policy", type=Path, default=Path(__file__).parent / "runtime/easyeda-policy.json")
    parser.add_argument("--eda-cli", type=Path)
    parser.add_argument("--python-win", type=Path)
    parser.add_argument("--node", type=Path)
    parser.add_argument("--powershell", type=Path)
    opts = parser.parse_args()
    DIRECTORY = opts.secret.parent / "agents"
    CAPS = capabilities(opts.models)
    if not re.fullmatch(r"172\.(1[6-9]|2\d|3[01])\.\d+\.1", opts.host):
        parser.error("Use the Coze Docker gateway")
    WORK = Path(__file__).resolve().parents[3] / ".runtime" / "codex-session"
    WORK.mkdir(parents=True, exist_ok=True)
    if not opts.secret.exists():
        with os.fdopen(os.open(opts.secret,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:
            f.write(secrets.token_urlsafe(48))
    TOKEN = b"Bearer " + opts.secret.read_bytes().strip()
    if len(TOKEN) < 50:
        raise ValueError("Invalid token")
    CARD = dict(name="Codex",version="1.2",description="当前 Windows 账号的 Codex CLI · 使用已绑定的平台技能",
                supportedInterfaces=[dict(url=f"http://{opts.host}:19094",protocolBinding="HTTP+JSON",protocolVersion="1.0")],
                capabilities={"extensions":[dict(uri=EXTENSION, required=False, params=CAPS),dict(uri=codex_skills.URI, required=False)]},defaultInputModes=["text/plain","image/png","image/jpeg","image/webp"],defaultOutputModes=["text/plain"],
                securitySchemes={"bearer":{"httpAuthSecurityScheme":{"scheme":"Bearer"}}},
                securityRequirements=[{"schemes":{"bearer":{"list":[]}}}],
                skills=[dict(id="codex",name="Codex",description="Local workspace with selected Studio skills",tags=["engineering"])])
    with Service((opts.host,19094),Handler) as service:
        service.token, service.card = TOKEN, CARD
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=service.shutdown, daemon=True).start())
        marker = DIRECTORY / ".codex-local.json"
        marker.write_text(json.dumps(dict(origin=f"http://{opts.host}:19094",pid=os.getpid())))
        try:
            print("Codex A2A ready", os.getpid(), flush=True)
            service.serve_forever()
        finally:
            marker.unlink(missing_ok=True)
