"""Check assembled browser assets and exercise the patched workflow model service offline."""
import argparse
import re
from admin_page import admin_page, provider_script
import subprocess
from pathlib import Path

from activate import library_script
from web_node import CHUNKS, patch


def check(name, src):
    subprocess.run(["node", "--check", "-"], input=src, check=True)
    print(name, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("releases", type=Path)
    parser.add_argument("--wsl", action="store_true", help="Check releases in WSL using Windows Node.js")
    args = parser.parse_args()
    subprocess.run(["node", "--test", str(Path(__file__).with_name("providers.test.cjs")),
                    str(Path(__file__).with_name("eprj3-tools.test.cjs")),
                    str(Path(__file__).with_name("teamo") / "panel.test.cjs"),
                    str(Path(__file__).with_name("plugin-groups.test.cjs")), str(Path(__file__).with_name("node-ui.test.cjs"))], check=True)
    check("library", library_script())
    admin_path=args.releases.parent.parent / 'backend/conf/admin/index.html'
    html=subprocess.check_output(["wsl.exe","-u","root","--exec","cat",admin_path.as_posix()]) if args.wsl else admin_path.read_bytes()
    result=admin_page(html.decode())
    for index,script in enumerate(re.findall(r"<script(?: [^>]*)?>(.*?)</script>",result,re.S)):
        if script.strip():
            check("admin-"+str(index),script.encode())
    model_chunks = []
    for filename in (*CHUNKS, "index~0.7326c27f.js", "index~2.1453ac4f.js"):
        original = args.releases / ("original-" + filename)
        if args.wsl:
            raw = subprocess.check_output(["wsl.exe", "-u", "root", "--exec", "cat", original.as_posix()])
        else:
            raw = original.read_bytes()
        patched = patch(filename, raw.decode()).encode()
        check(filename, patched)
        if filename == CHUNKS[0]:
            subprocess.run(["node", str(Path(__file__).with_name("eprj3-chunk.test.cjs"))], input=patched, check=True)
        if filename in (CHUNKS[0], CHUNKS[2]):
            model_chunks.append(patched)
    subprocess.run(["node", str(Path(__file__).with_name("check_model_refresh.cjs"))],
                   input=b"\n".join([provider_script().encode(), *model_chunks]), check=True)
