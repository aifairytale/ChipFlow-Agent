"""Host-only journal and bounded asynchronous execution behind the private UDS."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import secrets
import threading
import time

from cli_contract import TOOLS
from cli_validation import SCOPE, artifact, fingerprint, needs_approval, scope, validate
from native_policy import check_scope

DEFAULT = {"enabled": True, "levels": ["read", "session", "invoke"], "interactive_review": False}
ID = re.compile("[a-f0-9]{32}")


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


def access(root):
    settings = DEFAULT.copy()
    config = root / "access.json"
    if config.exists():
        if config.stat().st_mode & 0o077:
            raise ValueError("CLI 授权文件必须为本机私有")
        supplied = json.loads(config.read_text("utf8"))
        if (not isinstance(supplied, dict) or set(supplied) - set(DEFAULT)
                or type(supplied.get("enabled", False)) is not bool
                or type(supplied.get("interactive_review", False)) is not bool
                or not isinstance(supplied.get("levels", []), list)
                or not set(supplied.get("levels", [])) <= {"read", "session", "invoke", "admin"}):
            raise ValueError("CLI 授权配置格式不正确")
        settings.update(supplied)
    allowed = [name for name, row in TOOLS.items() if settings["enabled"] is True and
               row["level"] in settings["levels"] and
               (row["level"] != "admin" or settings["interactive_review"] is True)]
    return allowed, settings["interactive_review"] is True


class CLIJobs:
    def __init__(self, desktop, root, lock):
        self.desktop, self.root, self.lock = desktop, root, lock
        root.mkdir(mode=0o700, exist_ok=True)
        if root.stat().st_mode & 0o077:
            raise ValueError("CLI 工作目录必须为本机私有")
        self.allowed, self.review = access(root)
        if not getattr(desktop, "has_eda", True):
            self.allowed = [name for name in self.allowed if name == "cli_detect"]
        desktop.config["cli"] = self.allowed
        desktop.config["cli_review"] = self.review
        self.guard = threading.Lock()
        self.capacity = threading.BoundedSemaphore(8)
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="cli")
        self.active = {}
        self.cleanup = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cli-cleanup")
        # A worker restart cannot prove that the editor stopped an in-flight operation.
        for file in root.glob("*.json"):
            if not ID.fullmatch(file.stem):
                continue
            state = json.loads(file.read_text("utf8"))
            if state["state"] in ("running", "queued", "review"):
                self.persist(state, "unknown", {"ok": False, "execution_state": "unknown",
                                                "request_id": state["id"], "operation": state["operation"],
                                                "error": "执行器重启，请核实编辑器状态，禁止重放"})
                file.with_suffix(".review").unlink(missing_ok=True)
                file.with_suffix(".grant").unlink(missing_ok=True)
            elif (time.time() - state["updated"] > 7 * 86400 and state["state"] != "unknown"
                  and "_project" not in state.get("reply", {}) and self.ended(state["scope"])):
                file.unlink()

    def persist(self, state, status, result=None):
        state.update(state=status, updated=time.time())
        if result is not None:
            state["reply"] = result
        write(self.root / (state["id"] + ".json"), state)
        return state

    def read(self, key, owner):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise ValueError("无效的回执编号")
        path = self.root / (key + ".json")
        if not path.is_file():
            raise ValueError("未找到 CLI 回执")
        state = json.loads(path.read_text("utf8"))
        if state["scope"] != owner:
            raise ValueError("回执不属于本任务")
        return state

    def ask(self, state, req):
        if not self.review:
            raise ValueError("只允许预审脚本，管理命令和自定义脚本须启用本机逐次审核")
        if req["operation"] == "cli_invoke":
            # Obtain the current copy digest inside the trusted Windows boundary.
            # The editor verifies it again immediately before executing the approved bytes.
            with self.lock:
                prepared = self.desktop.invoke_cli(dict(user=req["user"], space=req["space"], task=req["task"],
                    operation="cli_prepare", body={"session": req["body"]["session"]}))
            if not prepared.get("ok") or not re.fullmatch(r"[a-f0-9]{64}", prepared.get("revision", "")):
                raise ValueError("找不到可审核的自有工程副本，或存在未核实的操作")
            req["revision"] = prepared["revision"]
            state["digest"] = fingerprint(req)
            state["revision"] = req["revision"]
        path = self.root / (state["id"] + ".review")
        token = self.root / (state["id"] + ".grant")
        details = dict(scope=state["scope"], operation=req["operation"], body=req["body"],
                       digest=state["digest"], revision=req.get("revision"),
                       artifact_sha256=req.get("artifact", {}).get("sha256"), expires=time.time() + 120)
        if "code_file" in req["body"]:
            details["source"] = artifact(req).decode("utf8")
        write(path, details)
        self.persist(state, "review")
        print("CLI review", state["id"], flush=True)
        try:
            while time.time() < details["expires"]:
                if self.ended(state["scope"]):
                    raise ValueError("所属任务已结束")
                if token.exists():
                    if token.read_text().strip() != state["digest"]:
                        raise ValueError("审批被拒绝或摘要不匹配")
                    state["approved"] = time.time()
                    req["approved"] = state["digest"]
                    return
                time.sleep(.4)
            raise ValueError("本机审批超时，未执行")
        finally:
            token.unlink(missing_ok=True)
            path.unlink(missing_ok=True)

    def ended(self, owner):
        return (self.root / (owner + ".ended")).is_file()

    def execute(self, state, req):
        op, owner = req["operation"], state["scope"]
        try:
            if op != "cli_finish" and needs_approval(req):
                self.ask(state, req)
            with self.lock:
                if op != "cli_finish":
                    allowed, review = access(self.root)
                    if self.ended(owner) or op not in allowed or (needs_approval(req) and not review):
                        raise ValueError("任务已结束或操作权限已撤销")
                self.persist(state, "running")
                result = self.desktop.invoke_cli(req)
            if not isinstance(result, dict):
                raise RuntimeError("Invalid CLI result")
            phase = result.get("execution_state") or ("completed" if result.get("ok") and
                    result.get("business_ok", True) and result.get("valid", True) else "failed")
        except Exception as e:
            phase = "unknown" if state["state"] == "running" and op in ("cli_open", "cli_invoke") else "failed"
            result = {"ok": False, "error": str(e)[:250] if isinstance(e, ValueError) else "本机执行失败 " + type(e).__name__}
        result.update(request_id=state["id"], operation=op, execution_state=phase)
        try:
            self.persist(state, phase, result)
            print("CLI", op, state["id"], phase, flush=True)
        finally:
            with self.guard:
                self.active.pop(state["id"], None)
            if op != "cli_finish":
                self.capacity.release()

    def handle(self, packet):
        check_scope(packet, self.desktop.user, self.desktop.space)
        owner, op = scope(packet), packet["operation"]
        if op == "cli_ack":
            with self.lock:
                entry = self.read(packet["request_id"], owner)
                result = entry.get("reply", {})
                if (entry["operation"] != "cli_invoke" or entry.get("session") != packet.get("session")
                        or result.get("revision") != packet.get("sha256")):
                    raise ValueError("工程回执的会话或版本不一致")
                if "_project" not in result and result.get("artifacts") == [packet["artifact_id"]]:
                    return {"ok": True}
                match = re.fullmatch(r"cf_([a-f0-9]{32})_[a-f0-9]{32}_\d+", result.get("_source", ""))
                if (not match or "_project" not in result
                        or packet["artifact_id"] != "cf_" + match[1] + "_" + entry["id"] + "_0"):
                    raise ValueError("没有匹配的工程副本")
                ack = self.desktop.invoke_cli(dict(user=packet["user"], space=packet["space"], task=packet["task"],
                    operation=op, body=dict(session=packet["session"], digest=entry["digest"])))
                if not ack.get("ok"):
                    raise ValueError("工程已保存，需本机核查回执")
                result.pop("_project")
                result.pop("_source")
                result.update(artifacts=[packet["artifact_id"]], download=packet["download"])
                self.persist(entry, entry["state"], result)
                return {"ok": True}
        if op == "cli_poll":
            state = self.read(packet["request_id"], owner)
            return {"request_id": state["id"], "state": state["state"], "reply": state.get("reply")}
        req = {k: packet[k] for k in (*SCOPE, "operation", "body", "artifact") if k in packet}
        if op == "cli_finish":
            (self.root / (owner + ".ended")).touch()
            req["body"] = {}
        else:
            if self.ended(owner) or op not in self.allowed or op not in access(self.root)[0]:
                raise ValueError("当前任务未获此 CLI 操作权限")
            validate(req)
        digest = fingerprint(req)
        # Retry only polls. Preserve the original idempotency key even after
        # the operator's grant has been bound to a specific copy revision.
        cleanup = op == "cli_finish"
        unique = cleanup or needs_approval(req)
        key = digest[:32] if unique else secrets.token_hex(16)
        with self.guard:
            if unique and (self.root / (key + ".json")).exists():
                previous = self.read(key, owner)
                if previous.get("request_digest", previous["digest"]) != digest:
                    raise ValueError("请求摘要冲突")
                return {"request_id": key, "state": previous["state"]}
            if not cleanup and not self.capacity.acquire(blocking=False):
                raise ValueError("本机 CLI 队列已满")
            try:
                state = self.persist(dict(id=key, scope=owner, digest=digest, request_digest=digest,
                                          session=req["body"].get("session"), operation=op), "queued")
                executor = self.cleanup if cleanup else self.pool
                self.active[key] = executor.submit(self.execute, state, req)
            except Exception:
                if not cleanup:
                    self.capacity.release()
                raise
        return {"request_id": key, "state": "queued"}

    def close(self):
        self.pool.shutdown(wait=True)
        self.cleanup.shutdown(wait=True)
