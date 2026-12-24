"""Build the offline execution image. Only pre-approved pinned dependencies enter the image."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
IMAGE = "chipflow/skills:1"
BASE = "python:3.12-slim-bookworm"


def prepare(root, cache, native=False):
    cache.mkdir(exist_ok=True, parents=True)
    for name, (version, integrity) in json.loads((HERE / "runtime-lock.json").read_text()).items():
        if native and name == "node-linux-x64":
            continue
        filename = f"{name}-{version}.tgz"
        archive = cache / filename
        if not archive.exists():
            url = f"https://registry.npmjs.org/{name}/-/{filename}"
            tmp = archive.with_suffix(".part")
            subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "3",
                            "--max-time", "150", "-o", str(tmp), url], check=True)
            tmp.replace(archive)
        if "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode() != integrity:
            raise ValueError("Invalid checksum for " + filename)
        with tarfile.open(archive) as package:
            for entry in package:
                path = PurePosixPath(entry.name)
                if not entry.isfile() or path.parts[0] != "package" or ".." in path.parts:
                    continue
                if name == "node-linux-x64":
                    if entry.name not in {"package/bin/node", "package/LICENSE"}:
                        continue
                    dest = root / ("node" if entry.name.endswith("/node") else "NODE_LICENSE")
                else:
                    dest = root / "node_modules" / name / path.relative_to("package")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as stream:
                    shutil.copyfileobj(package.extractfile(entry), stream)
    if not native:
        (root / "node").chmod(0o755)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--windows-deps":
        prepare(HERE.parents[3] / ".runtime" / "native-modules", Path(sys.argv[2]), native=True)
        return
    if os.uname().machine != "x86_64":
        raise RuntimeError("This lockfile targets Linux x86_64")
    cache = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".cache" / "chipflow-skills"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(root, cache)
        if "--download-only" in sys.argv:
            return
        shutil.copyfile(HERE / "runner.py", root / "runner.py")
        (root / "Dockerfile").write_text(f"""FROM {BASE}
COPY node /usr/local/bin/node
COPY NODE_LICENSE /opt/NODE_LICENSE
COPY node_modules /node_modules
COPY runner.py /opt/runner.py
WORKDIR /work
USER 65534:65534
ENTRYPOINT ["python","-I","-B","/opt/runner.py"]
""")
        subprocess.run(["docker", "build", "--network=none", "--pull=false",
                        "-t", IMAGE, str(root)], check=True)
        subprocess.run(["docker", "run", "--rm", "--network=none", "--read-only",
                        "--entrypoint", "node", IMAGE, "-e",
                        "console.log(process.version); require('ajv'); require('ajv-formats'); require('ws')"], check=True)


if __name__ == "__main__":
    main()
