"""Offline runner. The native process also reuses the package and artifact codecs."""
import base64
import io
import json
import os
from pathlib import Path, PurePosixPath
import signal
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path("/work/skill")
MAX_ARTIFACT = 8 << 20
MAX_LOG = 12288


def local(name):
    if not isinstance(name, str) or any(ord(c)<32 or ord(c)==127 for c in name) or len(name.encode()) > 512 or "\\" in name or ":" in name:
        raise ValueError("Invalid path")
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ".." in p.parts or str(p) != name:
        raise ValueError("Unsafe path")
    if os.name == "nt" and any(Path(part).is_reserved() or part.endswith((" ", ".")) or
                                any(c in part for c in '<>|?*"') for part in p.parts):
        raise ValueError("Invalid Windows path")
    dest = ROOT / p
    if any(is_link(x) for x in (dest, *dest.parents)):
        raise ValueError("Symbolic links are not allowed")
    return dest


def is_link(p):
    if p.is_symlink():
        return True
    if os.name == "nt" and p.exists():
        return bool(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def extract(data, prefix="", folder="", budget=32 << 20):
    """Extract regular files only; never use extractall or follow archive links."""
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if len(archive.filelist) > 4096:
            raise ValueError("Too many entries")
        for entry in archive.filelist:
            if not entry.filename.startswith(prefix):
                continue
            name = entry.filename[len(prefix):]
            if entry.is_dir() and not name:
                continue
            target = local(folder + name.removesuffix("/"))
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if kind not in (0, stat.S_IFDIR, stat.S_IFREG) or entry.flag_bits & 1:
                raise ValueError("Encrypted files, special files and links are not allowed")
            if entry.is_dir():
                continue
            total += entry.file_size
            if total > budget or entry.file_size > MAX_ARTIFACT:
                raise ValueError("Package too large")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                f.write(archive.read(entry))
    return total


def unpack_files(req):
    ROOT.mkdir()
    os.chdir(ROOT)
    for d in ("inputs", "outputs"):
        local(d).mkdir()
    extract(base64.b64decode(req["archive"], validate=True), req.get("root", ""))
    budget = 32 << 20
    for item in req.get("inputs") or []:
        path = "inputs/" + item["name"]
        target = local(path)
        data = base64.b64decode(item["data"], validate=True)
        if item.get("unpack"):
            target.mkdir(parents=True)
            budget -= extract(data, folder=path + "/", budget=budget)
        else:
            budget -= len(data)
            if budget < 0:
                raise ValueError("Input size limit exceeded")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                f.write(data)


def unpack(req):
    unpack_files(req)
    return relative_script(req["script"])


def relative_script(name):
    script = local(name)
    if not script.is_file():
        raise ValueError("Script not found")
    if script.suffix in (".js", ".mjs", ".cjs"):
        return ["node", "--max-old-space-size=192", "--", str(script)]
    if script.suffix == ".py":
        return ["python", "-B", str(script)]
    raise ValueError("Only Node.js and Python scripts are supported")


def artifact(path):
    if path.is_dir():
        buf = io.BytesIO()
        total = 0
        paths = []
        for child in path.rglob("*"):
            if is_link(child):
                raise ValueError("Link in output")
            if child.is_file():
                local(child.relative_to(ROOT).as_posix())
                total += child.stat().st_size
                paths.append(child)
            if total > 32 << 20 or len(paths) > 2048:
                raise ValueError("Folder output exceeds limits")
        if not paths:
            return None
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
            for child in sorted(paths):
                z.write(child, child.relative_to(path.parent))
        raw, name = buf.getvalue(), path.name + ".zip"
    else:
        if not path.is_file() or path.stat().st_size > MAX_ARTIFACT:
            raise ValueError("Invalid or oversized output file")
        raw, name = path.read_bytes(), path.name
    if len(raw) > MAX_ARTIFACT:
        raise ValueError("File exceeds 8 MiB")
    return dict(name=name, data=base64.b64encode(raw).decode()), len(raw)


def run(req):
    command = unpack(req)
    args = req.get("args") or []
    if len(args) > 64 or not all(isinstance(a, str) and len(a.encode()) <= 100000 for a in args):
        raise ValueError("Invalid arguments")
    env = dict(HOME="/tmp", PATH="/usr/local/bin:/usr/bin:/bin", LANG="C.UTF-8",
               NODE_PATH="/node_modules", SKILL_DIR=str(ROOT),
               SKILL_INPUT_DIR=str(ROOT / "inputs"), SKILL_OUTPUT_DIR=str(ROOT / "outputs"))
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(command + args, stdin=subprocess.PIPE, stdout=out,
                                stderr=err, start_new_session=True, env=env, close_fds=True)
        expired = False
        try:
            proc.communicate(input=req.get("stdin", "").encode(), timeout=30)
        except subprocess.TimeoutExpired:
            expired = True
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        def log(f):
            f.seek(0)
            raw = f.read(MAX_LOG + 1)
            return raw[:MAX_LOG].decode(errors="replace") + ("\n…[truncated]" if len(raw)>MAX_LOG else "")
        result = dict(exit_code=124 if expired else proc.returncode, stdout=log(out),
                      stderr="Script exceeded 30s" if expired else log(err), files=[])
    if result["exit_code"] != 0:
        return result
    return collect(req, result)


def collect(req, result):
    targets = req.get("outputs") or []
    if not targets:
        targets = [p.relative_to(ROOT).as_posix() for p in sorted(local("outputs").iterdir())]
    if len(targets) > 16:
        raise ValueError("Specify at most 16 files or folders")
    total = 0
    for name in targets:
        item = artifact(local(name))
        if item is None:
            continue
        file, size = item
        total += size
        if total > MAX_ARTIFACT:
            raise ValueError("Combined output exceeds 8 MiB")
        result["files"].append(file)
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"error": str(exc)[:1024]}))
