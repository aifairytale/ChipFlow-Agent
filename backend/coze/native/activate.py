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

from admin_page import admin_page, provider_script


def library_script():
    js = Path(__file__).with_name("library.js").read_bytes()
    js = js.replace(b"/* shared dialog */",Path(__file__).with_name("dialog.js").read_bytes())
    js = js.replace(b"/* external-agent-picker */",Path(__file__).with_name("picker.js").read_bytes())
    js = js.replace(b"/* skills */",Path(__file__).with_name("skills.js").read_bytes())
    js = js.replace(b"/* skill picker */",Path(__file__).with_name("skill-picker.js").read_bytes())
    js = js.replace(b"/* skill editor */",Path(__file__).with_name("skill-editor.js").read_bytes())
    js = js.replace(b"/* skill runtime */",Path(__file__).with_name("skill-runtime.js").read_bytes())
    js = js.replace(b"/* skill page styles */",json.dumps(Path(__file__).with_name("skill-page.css").read_text(encoding="utf8")).encode())
    import base64
    js = js.replace(b"/* agent-icons */",Path(__file__).with_name("icons.js").read_bytes())
    js = js.replace(b"__CODEX_APP_ICON__",b"data:image/png;base64,"+base64.b64encode(Path(__file__).with_name("codex.png").read_bytes()))
    js = js.replace(b"__DSH_APP_ICON__",b"data:image/svg+xml;base64,"+base64.b64encode(Path(__file__).with_name("dsh.svg").read_bytes()))
    js = js.replace(b"/* providers */",provider_script().encode())
    groups = Path(__file__).with_name("plugin-groups.js").read_bytes()
    from eprj3_plugin import picker_config
    config = json.loads(Path(__file__).with_name("plugin-groups.json").read_text(encoding="utf8"))
    products = picker_config()
    config.update({key: product["groups"] for key, product in products.items()})
    metadata = {key: {"name": product["name"], "tools": product["tools"]} for key, product in products.items()}
    groups += b"\nconst ToolGroups=createToolGroups(" + json.dumps(config).encode() + b"," + json.dumps(metadata).encode() + b");\n"
    js = js.replace(b"/* plugin groups */",groups)
    notices = Path(__file__).with_name("preview-licenses.txt").read_bytes().replace(b"*/", b"* /")
    vendor = Path(__file__).with_name("preview-vendor.js").read_bytes()
    return b"/*!"+notices+b"*/\n"+vendor+b"\n"+js


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compose_dir", type=Path)
    parser.add_argument("binary", type=Path)

    parser.add_argument("--codex-origin")
    parser.add_argument("--dsh-origin")
    parser.add_argument("--web-only",action="store_true")
    opts = parser.parse_args()
    root = opts.compose_dir.resolve(strict=True)
    binary = opts.binary.resolve(strict=True)
    assets = root.parent / "chipflow" / "agents"
    assets.mkdir(exist_ok=True, parents=True, mode=0o700)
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
    target = "/opt/chipflow-agents"
    key = assets.parent / "agent.key"
    if not key.exists():
        if any(assets.glob("*/*.sealed")):
            raise RuntimeError("Restore the original agent.key")
        with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(os.urandom(32))
    if key.stat().st_size != 32:
        raise RuntimeError("Invalid key")
    webroot = "/usr/share/nginx/html"
    from web_node import node_mounts, write_web_asset
    chunks = node_mounts(versions, webroot)
    js = library_script()
    suffix = hashlib.sha256(js).hexdigest()[:12]
    filename = "chipflow-" + suffix + ".js"
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["docker","cp","coze-web:"+webroot+"/index.html",tmp+"/index.html"],check=True)
        index = Path(tmp,"index.html").read_text()
    import re
    index = re.sub(r'<script src="/chipflow-[a-f0-9]+\.js"></script>', "", index)
    if index.count("</body>") != 1:
        raise ValueError("Unexpected Coze index")
    index = index.replace("</body>", f'<script src="/{filename}"></script></body>')
    page = versions / ("index-" + suffix + ".html")
    write_web_asset(page, index.encode("utf8"))
    write_web_asset(versions / filename, js)
    admin_target="/app/resources/conf/admin/index.html"
    admin_source=root.parent / "backend/conf/admin/index.html"
    admin_html=admin_page(admin_source.read_text(encoding="utf8")).encode()
    admin_file=versions / ("admin-"+hashlib.sha256(admin_html).hexdigest()[:12]+".html")
    if not admin_file.exists():
        admin_file.write_bytes(admin_html)
    elif admin_file.read_bytes()!=admin_html:
        raise ValueError("Unexpected admin page digest")
    head, server = text.split("  coze-server:\n")
    server, web = server.split("  coze-web:\n")
    server = "".join(line for line in server.splitlines(True) if not any(
        key in line for key in [":"+admin_target+":",":/opt/chipflow-key:","CHIPFLOW_AGENT_KEY_FILE:",":/app/opencoze:",":/opt/chipflow-tasks",":/opt/chipflow-agents","CHIPFLOW_TASK_DIR:","CHIPFLOW_AGENT_DIR:"]))
    if "    volumes:\n" not in server or "    environment:\n" not in server:
        raise ValueError("Unexpected server configuration")
    server = server.replace("    volumes:\n","    volumes:\n      - "+json.dumps(str(admin_file)+":"+admin_target+":ro")+"\n      - "+json.dumps(str(release)+":/app/opencoze:ro")+"\n      - "+json.dumps(str(key)+":/opt/chipflow-key:ro")+"\n      - "+json.dumps(str(assets)+":"+target)+"\n",1)
    server = server.replace("    environment:\n","    environment:\n      CHIPFLOW_AGENT_KEY_FILE: /opt/chipflow-key\n      CHIPFLOW_AGENT_DIR: "+target+"\n",1)
    web = "".join(line for line in web.splitlines(True) if not any(
        key in line for key in [":"+webroot+"/chipflow-",":"+webroot+"/index.html:ro"]))
    if "    volumes:\n" not in web:
        web = "    volumes:\n"+web
    web = web.replace("    volumes:\n","    volumes:\n      - "+json.dumps(str(page)+":"+webroot+"/index.html:ro")+"\n      - "+json.dumps(str(versions/filename)+":"+webroot+"/"+filename+":ro")+"\n",1)
    targets = [mount.split(":")[1] for mount in chunks]
    web = "".join(line for line in web.splitlines(True) if not any(":"+t+":ro" in line for t in targets))
    web = web.replace("    volumes:\n","    volumes:\n"+"".join("      - "+json.dumps(m)+"\n" for m in chunks),1)
    if opts.codex_origin:
        if not re.fullmatch(r"http://172\.(1[6-9]|2\d|3[01])\.\d+\.1:19094", opts.codex_origin):
            raise ValueError("Expected a Docker gateway")
        if "CHIPFLOW_A2A_ORIGINS:" not in server:
            server = server.replace("    environment:\n","    environment:\n      CHIPFLOW_A2A_ORIGINS: "+opts.codex_origin+"\n",1)
        elif opts.codex_origin not in server:
            raise ValueError("Add the Codex origin to the existing trusted origins first")
    if opts.dsh_origin:
        if not re.fullmatch(r"http://172\.(1[6-9]|2\d|3[01])\.\d+\.1:19095", opts.dsh_origin):
            raise ValueError("Expected the DSH Docker gateway")
        match = re.search(r"^      CHIPFLOW_A2A_ORIGINS: ([^\n]+)$",server,re.M)
        if match:
            current = match.group(1).strip()
            if opts.dsh_origin not in current.split(","):
                if not re.fullmatch(r"[a-zA-Z0-9./:,_-]+",current):
                    raise ValueError("Unexpected trusted origin syntax")
                server=server[:match.start(1)]+current+","+opts.dsh_origin+server[match.end(1):]
        elif "CHIPFLOW_A2A_ORIGINS:" not in server:
            server=server.replace("    environment:\n","    environment:\n      CHIPFLOW_A2A_ORIGINS: "+opts.dsh_origin+"\n",1)
        else:
            raise ValueError("Check existing trusted origins")
    server += "  coze-web:\n"+web
    def compose(*args, capture=False):
        return subprocess.run(["docker", "compose", *args], cwd=root, check=True, capture_output=capture)

    def restart():
        services = ["coze-web"] if opts.web_only else ["coze-server", "coze-web"]
        compose("up", "-d", "--no-deps", "--pull", "never", "--force-recreate", *services)

    new = head + "  coze-server:\n" + server
    if opts.web_only:
        if str(release)+":/app/opencoze:ro" not in text:
            raise ValueError("Web-only deploy needs the already active server binary")
        if str(admin_file)+":"+admin_target+":ro" not in text:
            raise ValueError("Admin assets changed; deploy both services")
        new = text.split("  coze-web:\n")[0] + "  coze-web:\n" + web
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
            and volumes[admin_target]["source"] == str(admin_file)
            and volumes[admin_target]["read_only"]
            and volumes[target]["source"] == str(assets)
            and svc["environment"]["CHIPFLOW_AGENT_DIR"] == target
        ):
            raise RuntimeError("Unexpected mount configuration")
        if not opts.web_only:
            models = root.parent / "backend/conf/model/model_meta.json"
            if models.exists():
                original = models.read_bytes()
                meta = json.loads(original)
                for group in meta["provider2models"].values():
                    if "deepseek-flash" in group:
                        group["deepseek-flash"]["capability"].update(image_understanding=True, support_multi_modal=True)
                if json.loads(original) != meta:
                    backup.with_suffix(".models.json").write_bytes(original)
                    models.write_text(json.dumps(meta, ensure_ascii=False, indent=4)+"\n")
        changed = True
        restart()
        # On a cold WSL disk loading the server can take over 100 seconds.
        # Keep the rollback bounded, but don't roll back a healthy slow boot.
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            probe = subprocess.run(
                [
                    "docker",
                    "exec",
                    "coze-server",
                    "sh",
                    "-c",
                    "test -w /opt/chipflow-agents && grep -i ':22B8 .* 0A ' /proc/net/tcp* >/dev/null",
                ],
                capture_output=True,
            )
            if probe.returncode == 0:
                print("Coze listening on port 8888", flush=True)
                return
            if probe.stderr or probe.returncode != 1:
                state = subprocess.run(
                    ["docker", "inspect", "--format", "{{.State.Status}}", "coze-server"],
                    capture_output=True, text=True,
                )
                if state.stdout.strip() in {"exited", "dead"}:
                    raise RuntimeError("Coze exited during startup")
            time.sleep(2)
        raise RuntimeError("Coze startup timed out")
    except BaseException:
        if backup.with_suffix(".models.json").exists():
            models.write_bytes(backup.with_suffix(".models.json").read_bytes())
        override.write_bytes(backup.read_bytes())
        if changed:
            restart()
        raise


if __name__ == "__main__":
    main()
