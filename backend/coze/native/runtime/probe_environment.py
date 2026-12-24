"""Built-in read-only diagnostic. Never include an uploaded archive in this probe."""
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import subprocess

packages = {}
for manifest in Path("/node_modules").glob("*/package.json"):
    info = json.loads(manifest.read_text(encoding="utf-8"))
    packages[info["name"]] = info["version"]

print(json.dumps(dict(
    node=subprocess.check_output(["node", "--version"], text=True, timeout=5).strip(),
    npm=packages,
    python=platform.python_version(),
    distributions={d.name: d.version for d in metadata.distributions() if d.name},
    non_root=os.getuid() != 0,
    read_only=bool(os.statvfs("/").f_flag & os.ST_RDONLY),
    loopback_only={p.name for p in Path("/sys/class/net").iterdir()} == {"lo"},
)))
