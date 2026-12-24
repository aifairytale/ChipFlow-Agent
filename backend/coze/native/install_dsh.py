"""Install a private Windows x64 Node + official npm DeepSeek Harness for Studio."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

NODE = "24.24.0"
NODE_SHA256 = "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"
DSH = "0.3.0-rc.4"
RUNTIME = Path(__file__).resolve().parents[3] / ".runtime"


def windows_env(root, home):
    # Never inherit the invoking user's npm settings, DSH, API credentials or plugin paths.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "PATHEXT",
           "SystemDrive", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "OS") if k in os.environ}
    local = home / "AppData" / "Local"
    for dest in (local, home / "AppData" / "Roaming", home / "temp", home / ".dsh", home / ".agents"):
        dest.mkdir(parents=True, exist_ok=True)
    system = Path(env["SystemRoot"]) / "System32"
    env.update(PATH=os.pathsep.join(map(str, (root / "node", system, system.parent,
               system / "WindowsPowerShell" / "v1.0", system / "wbem"))),
               USERPROFILE=str(home), HOME=str(home), HOMEDRIVE=home.drive, HOMEPATH=str(home)[2:],
               APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(local),
               TEMP=str(home / "temp"), TMP=str(home / "temp"),
               DSH_TELEMETRY_DISABLED="1", DSH_HOME=str(home / ".dsh"), DSH_AGENTS_HOME=str(home / ".agents"),
               XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local"),
               XDG_CACHE_HOME=str(home / ".cache"), NO_COLOR="1")
    return env


def cli(root):
    return [str(root / "node/node.exe"), str(root / "app/node_modules/@deepseek-ai/dsh/lib/bin.js")]


def install(root):
    if os.name != "nt" or os.environ.get("PROCESSOR_ARCHITECTURE") != "AMD64":
        raise RuntimeError("Windows x64 required")
    if root.drive == "" or root == Path(root.anchor) or not root.is_dir():
        raise ValueError("Provide a private, dedicated installation directory")
    home = root / "install-home"
    env = windows_env(root, home)
    stem = f"node-v{NODE}-win-x64"
    if not (root / "node/node.exe").is_file():
        print("Installing private " + stem, flush=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            zip_path = Path(tmp) / "node.zip"
            with urllib.request.urlopen(f"https://nodejs.org/dist/v{NODE}/{stem}.zip", timeout=90) as src, zip_path.open("wb") as f:
                shutil.copyfileobj(src, f)
            if hashlib.sha256(zip_path.read_bytes()).hexdigest() != NODE_SHA256:
                raise ValueError("Node archive checksum mismatch")
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(tmp)
            (Path(tmp) / stem).rename(root / "node")
    node = root / "node/node.exe"
    if subprocess.check_output([node, "-v"], env=env, text=True).strip() != "v" + NODE:
        raise ValueError("Unexpected Node version")
    app = root / "app"
    app.mkdir(exist_ok=True)
    manifest = {"private": True, "name": "chipflow-coze-dsh", "version": "1.0.0",
                "dependencies": {"@deepseek-ai/dsh": DSH}}
    package = app / "package.json"
    if package.exists() and json.loads(package.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Use a clean installation directory for upgrades")
    package.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    env.update(npm_config_cache=str(root / "npm-cache"), npm_config_userconfig=str(home / ".npmrc"),
               npm_config_registry="https://registry.npmjs.org/", npm_config_update_notifier="false")
    print("Installing @deepseek-ai/dsh@" + DSH, flush=True)
    subprocess.run([node, root / "node/node_modules/npm/bin/npm-cli.js", "install",
                    "--ignore-scripts", "--no-fund", "--no-audit", "--fetch-retries=3"],
                   cwd=app, env=env, check=True)
    installed = json.loads((app / "node_modules/@deepseek-ai/dsh/package.json").read_text(encoding="utf-8"))
    if installed["version"] != DSH:
        raise ValueError("Unexpected DSH version")
    subprocess.run([*cli(root), "--version"], env=env, cwd=home, check=True)
    subprocess.run([*cli(root), "--profile", "headless", "--help"], env=env, cwd=home,
                   check=True, stdout=subprocess.DEVNULL)
    RUNTIME.mkdir(exist_ok=True)
    config = RUNTIME / "dsh.json"
    data = {"root": str(root), "version": DSH, "node": NODE}
    if config.exists() and json.loads(config.read_text(encoding="utf-8")) != data:
        raise ValueError("A different Studio installation is already configured")
    config.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("Coze DSH installed at", root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    install(parser.parse_args().directory.resolve())
