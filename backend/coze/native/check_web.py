"""Syntax check the fully assembled library and patched pinned chunks before activation."""
import argparse
import re
from admin_page import admin_page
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
                    str(Path(__file__).with_name("plugin-groups.test.cjs")), str(Path(__file__).with_name("node-ui.test.cjs"))], check=True)
    check("library", library_script())
    admin_path=args.releases.parent.parent / 'backend/conf/admin/index.html'
    html=subprocess.check_output(["wsl.exe","-u","root","--exec","cat",admin_path.as_posix()]) if args.wsl else admin_path.read_bytes()
    result=admin_page(html.decode())
    for index,script in enumerate(re.findall(r"<script(?: [^>]*)?>(.*?)</script>",result,re.S)):
        if script.strip():
            check("admin-"+str(index),script.encode())
    for filename in (*CHUNKS, "index~0.7326c27f.js", "index~2.1453ac4f.js"):
        original = args.releases / ("original-" + filename)
        if args.wsl:
            raw = subprocess.check_output(["wsl.exe", "-u", "root", "--exec", "cat", original.as_posix()])
        else:
            raw = original.read_bytes()
        check(filename, patch(filename, raw.decode()).encode())
