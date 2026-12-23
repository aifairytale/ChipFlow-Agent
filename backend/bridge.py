"""Session-scoped Windows bridge for Coze's local ExternalAgent node."""

import argparse
import contextlib
import hashlib
import json
import os
import re
import threading
import time

from agent import QUEUE, ROOT, RUNS, RUNTIME, Cancelled, JobError, check, dump, read, review
from eda import build, rules


def digest(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def materialize(job, folder, cancel, deadline, artifact):
    p = job["input"]
    raw = p["input"]
    stock = json.loads(p["inventory"])
    agent = (p.get("agent") or "codex").strip().lower() or "codex"
    if agent not in ("dsh", "codex"):
        raise JobError("仅支持 codex 或 dsh")
    artifact.update(agent=agent, input_hash=digest(raw))
    if not 1 <= len(raw.strip()) <= 24000 or stock["input_hash"] != digest(raw):
        raise JobError("需求为空、过长或与库存记录不匹配")
    if not all(
        isinstance(p.get(k), str) and p[k].strip() for k in ("architecture", "interfaces", "risks")
    ):
        raise JobError("缺少 DeepSeek 结构化方案，请查看大模型节点")
    dump(
        folder / "requirements.json", {k: p[k] for k in ("input", "architecture", "interfaces", "risks")}
    )
    dump(folder / "stock.json", stock)
    check(cancel, deadline)
    if stock["badge"] != rules.matches(raw):
        raise JobError("库存和 EDA 的参考板识别不一致，请更新工作流")
    facts, issues = artifact["eda"], artifact["issues"]
    devices, facts["library_source"] = build.resolve(stock, folder, cancel, deadline)
    decision = review(p, stock, devices, agent, folder, cancel, deadline)
    artifact["summary"] = decision["summary"]
    issues.extend(decision["issues"])
    build.create(folder, stock, devices, decision, cancel, deadline, facts, issues)
    if not facts.get("generated"):
        issues.append("本次没有可供导入的 EDA 工程")
    return "input-required"


def files_for(folder):
    targets = [
        "requirements.json",
        "review.json",
        "stock.json",
        "library.json",
        "bom.csv",
        "design.json",
        "plan.stdout",
        "plan.stderr",
        "build.stdout",
        "build.stderr",
        "build-report.json",
        "pcb-check.json",
        "netcheck.json",
    ]
    files = [folder / f for f in targets if (folder / f).is_file()]
    if (folder / "easyeda").is_dir():
        project = folder / "easyeda"
        for suffix in ("eprj3", "esch2", "epcb2", "ecfg", "evar"):
            files.extend(
                sorted(
                    f
                    for f in project.rglob("*." + suffix)
                    if ".tmp" not in f.parts and not f.is_symlink()
                )
            )
    return files


def response(artifact, folder, status):
    files = files_for(folder)
    manifest = folder / "manifest.json"
    artifact["artifacts"] = [p.relative_to(ROOT).as_posix() for p in [manifest, *files]]
    dump(
        manifest,
        dict(
            protocol=1,
            status=status,
            **artifact,
            sha256={f.relative_to(folder).as_posix(): build.digest(f.read_bytes()) for f in files},
        ),
    )
    return dict(
        version=1, id=artifact["id"], status=status, artifact=json.dumps(artifact, ensure_ascii=False)
    )


def process(path):
    task = path.stem
    if not re.fullmatch("[0-9a-f]{32}", task) or path.is_symlink():
        return
    running = path.with_suffix(".running")
    cancel = path.with_suffix(".cancel")
    result = path.with_suffix(".result")
    folder = RUNS / task
    if result.exists() or folder.exists() or running.exists():
        return
    try:
        path.rename(running)
    except (PermissionError, FileNotFoundError):
        return
    try:
        job = read(running, 128 * 1024)
        if job["id"] != task or job["version"] != 1 or not isinstance(job["input"], dict):
            raise JobError("任务格式无效")
        deadline = min(int(job["expires_at"]), time.time() + 1200) - 2
        check(cancel, deadline)
        folder.mkdir(parents=True, exist_ok=False)
        artifact = dict(
            id=task,
            input_hash=digest(job["input"]["input"]),
            agent="unknown",
            summary="",
            issues=[],
            artifacts=[],
            eda={},
        )
        status = "failed"
        try:
            status = materialize(job, folder, cancel, deadline, artifact)
        except JobError as exc:
            artifact["issues"].append(str(exc))
            artifact["summary"] = "任务执行失败，请查看本机 manifest.json 和节点状态"
        except Cancelled:
            raise
        except Exception as exc:
            artifact["issues"].append("执行异常 " + type(exc).__name__)
            artifact["summary"] = "本地任务异常，未通过核验"
            import traceback

            (folder / "exception.log").write_text(traceback.format_exc(), encoding="utf-8")
        check(cancel, deadline)
        data = response(artifact, folder, status)
        check(cancel, deadline)
        dump(result, data)
        print(task, status, flush=True)
    except Cancelled:
        if folder.is_dir():
            dump(folder / "cancelled.json", dict(id=task, status="cancelled"))
        print(task, "cancelled", flush=True)
    except Exception as exc:
        print(task, type(exc).__name__, flush=True)
    finally:
        running.unlink(missing_ok=True)


@contextlib.contextmanager
def single():
    # Kernel locks disappear on exit, including crashes. Never delete a live lock.
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / "worker.lock").open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    options = parser.parse_args()
    QUEUE.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(parents=True, exist_ok=True)
    with single():
        pid = RUNTIME / "worker.pid"
        pid.write_text(str(os.getpid()))
        stop = RUNTIME / "worker.stop"
        stop.unlink(missing_ok=True)
        heartbeat = QUEUE / "bridge.ready"
        done = threading.Event()

        def announce():
            while not done.wait(5):
                heartbeat.touch()

        heartbeat.touch()
        thread = threading.Thread(target=announce, daemon=True)
        thread.start()
        print("Local ChipFlow bridge ready", os.getpid(), flush=True)
        try:
            while not stop.exists():
                for path in sorted(QUEUE.glob("*.task"), key=lambda p: p.name):
                    if stop.exists():
                        break
                    process(path)
                if options.once:
                    return
                time.sleep(0.5)
        finally:
            done.set()
            thread.join()
            heartbeat.unlink(missing_ok=True)
            pid.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
