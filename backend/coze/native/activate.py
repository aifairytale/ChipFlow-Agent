"""Deploy one versioned bind mount to an existing WSL Coze Studio 0.5.1 compose stack."""

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compose_dir", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("queue_dir", type=Path)
    opts = parser.parse_args()
    root = opts.compose_dir.resolve(strict=True)
    binary = opts.binary.resolve(strict=True)
    queue = opts.queue_dir.resolve()
    queue.mkdir(exist_ok=True, parents=True)
    override = root / "docker-compose.override.yml"
    text = override.read_text()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    versions = root.parent / "chipflow/releases"
    versions.mkdir(parents=True, exist_ok=True, mode=0o700)
    sha = hashlib.sha256(binary.read_bytes()).hexdigest()
    release = versions / ("opencoze-" + sha[:12])
    if not release.exists():
        shutil.copy2(binary, release)
    if hashlib.sha256(release.read_bytes()).hexdigest() != sha or not os.access(release, os.X_OK):
        raise RuntimeError("Bad executable")
    backup = versions / ("override-" + stamp + ".yml")
    with backup.open("xb") as f:
        os.chmod(backup, 0o600)
        f.write(override.read_bytes())
    print(f"Backup {backup} SHA256 {sha}", flush=True)
    target = "/opt/chipflow-tasks"
    if text.count("  coze-server:\n") != 1:
        raise RuntimeError("Expected a coze-server block in the local override")
    head, server = text.split("  coze-server:\n")
    mounts = [str(release) + ":/app/opencoze:ro", str(queue) + ":" + target]
    if "CHIPFLOW_TASK_DIR:" in server:
        lines = server.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if ":/app/opencoze:ro" in line:
                lines[i] = "      - " + json.dumps(mounts[0]) + "\n"
        server = "".join(lines)
    else:
        if not server.startswith("    volumes:\n") or "    environment:\n" not in server:
            raise RuntimeError("Expected existing Coze volumes and environment")
        server = server.replace(
            "    volumes:\n",
            "    volumes:\n" + "".join("      - " + json.dumps(s) + "\n" for s in mounts),
            1,
        )
        server = server.replace(
            "    environment:\n", "    environment:\n      CHIPFLOW_TASK_DIR: " + target + "\n", 1
        )

    def compose(*args, capture=False):
        return subprocess.run(["docker", "compose", *args], cwd=root, check=True, capture_output=capture)

    def restart():
        compose("up", "-d", "--no-deps", "--pull", "never", "--force-recreate", "coze-server")

    new = head + "  coze-server:\n" + server
    changed = False
    try:
        override.write_text(new)
        compose("config", "-q")
        config = json.loads(compose("config", "--format", "json", capture=True).stdout)
        svc = config["services"]["coze-server"]
        volumes = {v["target"]: v for v in svc["volumes"]}
        if not (
            volumes["/app/opencoze"]["source"] == str(release)
            and volumes["/app/opencoze"]["read_only"]
            and volumes[target]["source"] == str(queue)
            and svc["environment"]["CHIPFLOW_TASK_DIR"] == target
        ):
            raise RuntimeError("Unexpected mount configuration")
        changed = True
        restart()
        for _ in range(50):
            probe = subprocess.run(
                [
                    "docker",
                    "exec",
                    "coze-server",
                    "sh",
                    "-c",
                    "test -w /opt/chipflow-tasks && grep -i ':22B8 .* 0A ' /proc/net/tcp* >/dev/null",
                ],
                capture_output=True,
            )
            if probe.returncode == 0:
                print("Coze listening on port 8888", flush=True)
                return
            time.sleep(2)
        raise RuntimeError("Coze startup timed out")
    except BaseException:
        override.write_bytes(backup.read_bytes())
        if changed:
            restart()
        raise


if __name__ == "__main__":
    main()
