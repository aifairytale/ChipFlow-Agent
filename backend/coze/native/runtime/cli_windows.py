"""Editor-side adapter. Runs in a fresh Windows process behind the shared desktop lock."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile

import runner
from cli_contract import DETECTOR, DETECTOR_SHA256, TOOLS
from cli_validation import SESSION_COMMANDS, artifact, fingerprint, needs_approval, scope, validate
from native_policy import portable

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STORE = Path(__file__).resolve().parents[4] / ".runtime" / "cli-986"


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


def redact(value):
    """Do not return a Windows path, editor logs or raw diagnostics to the model."""
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()
                if k not in {"installDir", "executable", "path", "raw", "logs", "stack"}}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"(?i)(?<!\w)(?:[a-z]:[\\/]|\\\\)[^\r\n]*", "[本机路径]", value)
    return value


def run(exe, argv, timeout=25, text=False):
    if not exe or not exe.is_file():
        raise ValueError("未配置本机程序，请先 cli_detect")
    if len(subprocess.list2cmdline([str(exe), *argv]).encode("utf-16-le")) > 64000:
        raise ValueError("命令过长，请用 code_file")
    with tempfile.TemporaryFile() as out:
        proc = subprocess.run([str(exe), *argv], stdin=subprocess.DEVNULL, stdout=out,
                              stderr=subprocess.DEVNULL, cwd=exe.parent, timeout=timeout, creationflags=HIDDEN)
        out.seek(0)
        raw = out.read((16 << 20) + 1)
    if len(raw) > 16 << 20:
        raise ValueError("CLI 输出过大，请缩小查询")
    value = raw.decode("utf-8-sig", "replace").strip()
    if text:
        return {"ok": proc.returncode == 0, "value": value[:16000]}
    try:
        data = json.loads(value)
    except json.JSONDecodeError as e:
        raise ValueError("CLI 未返回有效 JSON") from e
    if not isinstance(data, dict) or type(data.get("ok")) is not bool:
        raise ValueError("无效 CLI 响应")
    return data


def detect(pwsh, body, binary):
    if hashlib.sha256(DETECTOR.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != DETECTOR_SHA256:
        raise ValueError("安装检测脚本与已审核快照不一致")
    seconds = body.get("timeout", 20)
    argv = ["-NoProfile", "-NonInteractive", "-File", str(DETECTOR), "-TimeoutSec", str(seconds)]
    if body.get("doctor"):
        argv.append("-Doctor")
    if body.get("no_probe"):
        argv.append("-NoProbe")
    result = run(pwsh, argv, min(620, 3 * seconds + 15))
    selected = result.get("selected") or {}
    for k in ("cliCapable", "probed"):
        result[k] = selected.get(k)
    result["configured"] = bool(binary and binary.is_file())
    result["selectedMatchesConfig"] = bool(binary and selected.get("executable") and
                                            Path(selected["executable"]).resolve() == binary.resolve())
    if body.get("text"):
        # Keep the JSON contract and include the official human-readable rendering.
        text_argv = [a for a in argv if a != "-Doctor"] + ["-Text"]
        result["text"] = run(pwsh, text_argv, min(620, 3 * seconds + 15), text=True)["value"]
    return {"ok": result["ok"], "value": redact(result)}


def stage_project(req, directory):
    payload = artifact(req)
    name = portable(req["artifact"]["name"])
    if "/" in name:
        raise ValueError("无效文件名")
    directory.mkdir()
    if name.lower().endswith(".zip"):
        previous = runner.ROOT
        try:
            runner.ROOT = directory
            runner.extract(payload)
        finally:
            runner.ROOT = previous
        indexes = list(directory.rglob("*.eprj3"))
        if len(indexes) != 1:
            raise ValueError("ZIP 必须仅包含一个 .eprj3 工程")
        return indexes[0]
    if not name.lower().endswith((".eprj", ".eprj2", ".eprj3", ".elib")):
        raise ValueError("不支持的工程类型")
    index = directory / name
    index.write_bytes(payload)
    return index


def project_archive(folder):
    buf = io.BytesIO()
    total = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for file in sorted(folder.rglob("*")):
            if runner.is_link(file):
                raise ValueError("工程包含链接，已保留副本")
            if file.is_dir():
                continue
            size = file.stat().st_size
            total += size
            if not stat.S_ISREG(file.stat().st_mode) or total > 32 << 20 or size > 8 << 20 or len(z.filelist) >= 4096:
                raise ValueError("工程副本过大")
            z.write(file, file.relative_to(folder).as_posix())
    if buf.tell() > 8 << 20:
        raise ValueError("工程压缩包超过 8 MB，已保留副本")
    return buf.getvalue()


def stable_copy(folder):
    # This checks file-system stability, not application-level persistence. The
    # approved body itself must await the appropriate Source API barrier.
    previous = project_archive(folder)
    for _ in range(8):
        time.sleep(.35)
        current = project_archive(folder)
        if current == previous:
            return current
        previous = current
    raise ValueError("工程仍在同步，已保留副本，请核实编辑器状态")


def options(body, *keys):
    args = []
    for key in keys:
        if key not in body:
            continue
        val = body[key]
        if not isinstance(val, str):
            val = json.dumps(val, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        args.extend(["--" + key.replace("_", "-"), val])
    return args


def doc_index(op, value):
    # A bare CLI help response can contain hundreds of entries and the entire
    # call convention table. Return names only, even for small extension lists.
    if isinstance(value, dict):
        entries = next((value[k] for k in ("types", "extensions", "classes", "groups", "matches")
                        if isinstance(value.get(k), (dict, list))), value)
    else:
        entries = value
    if isinstance(entries, dict):
        entries = list(entries)
    if not isinstance(entries, list):
        entries = []
    index = []
    for item in entries[:12]:
        if isinstance(item, dict):
            item = next((item[k] for k in ("name", "className", "title", "key")
                         if isinstance(item.get(k), str)), None)
        if isinstance(item, str):
            index.append(item[:160])
    hint = ("用 class_name 查询扩展接口组，再配合 method_name 查询方法"
            if op == "cli_doc_external" else "用 search 定位类型，再用 class_name 查询详情")
    return {"total": len(entries), "index": index, "next": hint}


def limited(op, reply, body):
    data = redact(reply)
    if op.startswith("cli_doc_"):
        val = data.get("value")
        if data.get("ok") and not ("search" in body or "class_name" in body):
            data.update(truncated=True, value=doc_index(op, val))
            return data
        if isinstance(val, dict) and isinstance(val.get("matches"), list) and len(val["matches"]) > 12:
            val["matches"] = val["matches"][:12]
            data["truncated"] = True
        if len(json.dumps(val, ensure_ascii=False)) > 18000:
            if isinstance(val, dict):
                summary = {k: v[:8] if isinstance(v, list) else list(v)[:10] if isinstance(v, dict)
                           else str(v)[:400] for k, v in list(val.items())[:14]}
            else:
                summary = val[:8] if isinstance(val, list) else str(val)[:500]
            data.update(truncated=True, value={"index": json.dumps(summary, ensure_ascii=False)[:5500],
                                               "next": "请用 search、class_name 或 method_name 缩小查询"})
    if op == "cli_format_validate":
        data["valid"] = data["ok"] and (data.get("value") or {}).get("ok") is True
    if len(json.dumps(data, ensure_ascii=False).encode()) > 100000:
        data.update(truncated=True, value={"hint": "输出过长，请缩小查询或在脚本内返回摘要"})
    return data


class Editor:
    def __init__(self, req, binary, pwsh, root=STORE):
        self.req, self.bin, self.pwsh = req, binary, pwsh
        self.dir = root / scope(req)
        self.state = self.dir / "sessions.json"
        self.sessions = json.loads(self.state.read_text("utf8")) if self.state.is_file() else {}

    def commit(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        save(self.state, self.sessions)

    def mine(self):
        if not self.sessions:
            return {}
        response = run(self.bin, ["session", "list"])
        if not response["ok"] or not isinstance(response.get("value"), list):
            raise ValueError("无法确认会话归属")
        owned = {}
        for row in response["value"]:
            sid = str(row.get("sessionId"))
            record = self.sessions.get(sid)
            if (record and row.get("origin") == "cli" and row.get("renderId") == record["render"]
                    and (row.get("path") or "") == record["path"]):
                owned[sid] = row
        return owned

    def finish(self):
        if not self.sessions:
            return {"ok": True, "value": {"remaining": 0}}
        mine = self.mine()
        for sid, record in list(self.sessions.items()):
            # A timed out invocation may still edit the copy. Never close it blindly.
            if record.get("pending") or record.get("retain"):
                continue
            if sid not in mine:
                # A previously CLI-owned render might have become a user window.
                # Never delete a copy while some other owner can still be using it.
                continue
            result = run(self.bin, ["session", "close", "--session", sid, "--destroy", "true"], 40)
            if result["ok"]:
                self.release(sid)
        return {"ok": not self.sessions, "value": {"remaining": len(self.sessions)}}

    def release(self, sid):
        entry = self.sessions.pop(sid)
        self.commit()
        if entry.get("copy"):
            target = self.dir / entry["copy"]
            if (re.fullmatch(r"copy-[a-f0-9]{24}", entry["copy"]) and target.exists()
                    and not runner.is_link(target) and target.resolve().parent == self.dir.resolve()):
                shutil.rmtree(target)
        if not self.sessions:
            self.state.unlink(missing_ok=True)
            if not any(self.dir.iterdir()):
                self.dir.rmdir()

    def open(self, body):
        if len(self.sessions) >= 4:
            raise ValueError("本任务会话已达 4 个")
        argv = ["open", "--headless", str(body.get("headless", True)).lower()]
        folder = None
        if "path" in body:
            self.dir.mkdir(parents=True, exist_ok=True)
            folder = self.dir / ("copy-" + secrets.token_hex(12))
            try:
                index = stage_project(self.req, folder)
            except Exception:
                if folder.is_dir():
                    shutil.rmtree(folder)
                raise
            argv.extend(["--path", str(index)])
        # --headless only hides the render. Keep cold startup in the tray as well.
        if body.get("headless", True) and not (run(self.bin, ["doctor"]).get("value") or {}).get("connected"):
            subprocess.Popen([str(self.bin), "--owner"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, cwd=self.bin.parent, creationflags=HIDDEN)
            for _ in range(25):
                time.sleep(1)
                if (run(self.bin, ["doctor"]).get("value") or {}).get("connected"):
                    break
            else:
                raise ValueError("后台启动未完成，请检查 doctor")
        result = run(self.bin, argv, 120)
        val = result.get("value") or {}
        if result["ok"] and val.get("sessionId"):
            sid = str(val["sessionId"])
            if (not re.fullmatch(r"[\w][\w.-]{0,159}", sid) or sid in self.sessions
                    or val.get("origin", "cli") != "cli" or val.get("renderId") is None):
                raise ValueError("打开会话未返回可确认的自有渲染，需本机核查")
            self.sessions[sid] = dict(render=val["renderId"], path=val.get("path") or "",
                                      headless=body.get("headless", True),
                                      copy=folder.name if folder else None,
                                      revision=self.req.get("artifact", {}).get("sha256"), source=body.get("path"))
            self.commit()
            result["sessionId"] = sid
        elif result["ok"]:
            raise ValueError("未收到 sessionId，需本机核查")
        elif folder:
            # Only remove when the CLI confirms no editor was created.
            if (result.get("error") or {}).get("code") in ("INVALID_ARGUMENT", "INVALID_PATH", "FILE_NOT_FOUND"):
                shutil.rmtree(folder)
            else:
                result["execution_state"] = "unknown"
        return result

    def revision(self, sid):
        item = self.sessions[sid]
        if item.get("pending") or item.get("retain"):
            raise ValueError("会话有未核实的操作")
        if not item.get("copy"):
            raise ValueError("自定义脚本须在已打开的工程副本上审核，不能使用空编辑器")
        return hashlib.sha256(project_archive(self.dir / item["copy"])).hexdigest()

    def invoke(self, body, sid):
        item = self.sessions[sid]
        if needs_approval(self.req) and self.revision(sid) != self.req.get("revision"):
            raise ValueError("工程副本已变化，请重新审核")
        if item.get("pending") or item.get("retain"):
            raise ValueError("此会话有未核实的执行结果，禁止重放")
        budget = body.get("timeout", 60000)
        argv = ["invoke", "--session", sid, "--timeout", str(budget)] + options(body, "fn", "ext_uuid", "args")
        with tempfile.TemporaryDirectory(prefix="cf-js-") as temp:
            if "code_file" in body:
                file = Path(temp) / "batch.js"
                file.write_bytes(artifact(self.req))
                argv.extend(["--code-file", str(file)])
            elif "code" in body:
                argv += ["--code", body["code"]]
            item["pending"] = fingerprint(self.req)
            self.commit()
            response = run(self.bin, argv, budget / 1000 + 12)
        err = response.get("error") or {}
        if err.get("code") == "REQUEST_TIMEOUT" or (err.get("cause") or {}).get("executionState") in ("running","unknown"):
            response["execution_state"] = "unknown"
            return response
        if isinstance(response.get("value"), dict) and response["value"].get("ok") is False:
            response["business_ok"] = False
        item.pop("pending")
        if needs_approval(self.req) and item["copy"]:
            # Keep the copy until the platform has persisted the result successfully.
            item["retain"] = fingerprint(self.req)
            self.commit()
            import base64
            content = stable_copy(self.dir / item["copy"])
            item["revision"] = hashlib.sha256(content).hexdigest()
            response["revision"] = item["revision"]
            response["_project"] = base64.b64encode(content).decode()
            response["_source"] = item["source"]
        self.commit()
        return response

    def perform(self):
        op = self.req["operation"]
        if op == "cli_prepare":
            sid = self.req["body"]["session"]
            if sid not in self.mine():
                raise ValueError("待审脚本缺少自有会话")
            return {"ok": True, "revision": self.revision(sid)}
        if op == "cli_ack":
            entry = self.sessions.get(self.req["body"]["session"])
            digest = self.req["body"]["digest"]
            if entry and entry.get("acknowledged") == digest:
                return {"ok": True}
            if not entry or entry.get("retain") != digest:
                raise ValueError("工程回执不匹配")
            entry.pop("retain")
            entry["acknowledged"] = digest
            self.commit()
            return {"ok": True}
        if op == "cli_finish":
            return self.finish()
        body = validate(self.req)
        if needs_approval(self.req) and self.req.get("approved") != fingerprint(self.req):
            raise ValueError("需要本机授权")
        if op == "cli_detect":
            return detect(self.pwsh, body, self.bin)
        if not self.bin or not self.bin.is_file():
            raise ValueError("未授权或找不到 CLI，请先 cli_detect")
        if op == "cli_open" or needs_approval(self.req):
            selection = detect(self.pwsh, {}, self.bin)["value"]
            if not selection["configured"] or not selection["selectedMatchesConfig"] or not selection["cliCapable"]:
                raise ValueError("检测到的可执行程序与本机授权不匹配，禁止启动会话、写入或管理操作")
            if op == "cli_invoke":
                doctor = run(self.bin, ["doctor"])
                info = doctor.get("value") or {}
                if not doctor["ok"] or not info.get("connected") or not info.get("versionMatch"):
                    raise ValueError("编辑器未连接或版本不匹配，禁止写入")
        if op == "cli_help":
            return run(self.bin, body.get("command", "").split() + ["--help"], text=True)
        if op == "cli_search":
            return run(self.bin, ["--search", body["query"]], text=True)
        if op == "cli_open":
            return self.open(body)
        if op == "cli_session_list":
            return {"ok": True, "value": [dict(sessionId=s, origin="cli", title=r.get("title"),
                    headless=r.get("headless"), revision=self.sessions[s]["revision"]) for s, r in self.mine().items()]}
        if op == "cli_format_validate":
            with tempfile.TemporaryDirectory(prefix="cf-format-") as tmp:
                source = Path(tmp) / "source.txt"
                source.write_bytes(artifact(self.req))
                return run(self.bin, ["format", "validate", "--file", str(source)]
                           + options(body, "lenient", "no_schema", "max_problems"), 60)
        if op == "cli_mode_switch":
            mode = run(self.bin, ["mode", "query"])
            if str((mode.get("value") or {}).get("mode")).lower() not in ("offline", "half_offline"):
                raise ValueError("不能切换 online 或未知模式")
        if op in SESSION_COMMANDS:
            sid = body["session"]
            if sid not in self.mine():
                raise ValueError("只能访问本次任务创建且身份一致的 CLI 会话")
            item = self.sessions[sid]
            if op == "cli_invoke":
                return self.invoke(body, sid)
            if op in ("cli_session_close", "cli_session_abort") and (item.get("pending") or item.get("retain")):
                raise ValueError("请先核实脚本状态和工程副本，禁止销毁")
        argv = TOOLS[op]["cmd"].split() + options(body, "session", "target", "search", "class_name",
                                                  "method_name", "new_window")
        if op == "cli_session_close":
            argv += ["--destroy", str(body.get("destroy", True)).lower()]
        result = run(self.bin, argv, 45)
        if result["ok"] and op in ("cli_session_close", "cli_session_abort"):
            if op == "cli_session_close" and not body.get("destroy", True) and not item.get("headless"):
                # Visible sessions may still own a live renderer. Do not remove their files.
                self.sessions[sid]["retain"] = True
                self.commit()
            else:
                self.release(sid)
        return result

    def execute(self):
        reply = self.perform()
        project = reply.pop("_project", None)
        result = limited(self.req["operation"], reply, self.req.get("body", {}))
        if project:
            result["_project"] = project
        return result
