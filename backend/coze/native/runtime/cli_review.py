"""Operator-only review on the WSL host. No approval API is available to Coze."""
import argparse
import json
from pathlib import Path
import re
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request_id", nargs="?")
    parser.add_argument("--root", type=Path, default=Path("/opt/ai-local/coze-studio-0.5.1/chipflow/eda-cli"))
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--approve", metavar="EXACT_SHA256")
    action.add_argument("--deny", action="store_true")
    action.add_argument("--status", action="store_true", help="Show operation states, never the project payload")
    args = parser.parse_args()
    if args.status:
        if args.request_id and not re.fullmatch("[0-9a-f]{32}", args.request_id):
            parser.error("invalid request id")
        rows = sorted(args.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in rows:
            if not re.fullmatch("[0-9a-f]{32}", path.stem) or (args.request_id and path.stem != args.request_id):
                continue
            state = json.loads(path.read_text("utf8"))
            pending = "_project" in state.get("reply", {})
            if args.request_id or pending or state["state"] in ("queued", "running", "review", "unknown"):
                info = {k: state.get(k) for k in ("id", "operation", "state", "updated", "approved", "revision")}
                info["awaiting_artifact_ack"] = pending
                print(json.dumps(info, ensure_ascii=True))
        return
    if not args.request_id:
        for p in args.root.glob("*.review"):
            print(p.stem)
        return
    if not re.fullmatch("[0-9a-f]{32}", args.request_id):
        parser.error("invalid request id")
    info = json.loads((args.root / (args.request_id + ".review")).read_text("utf8"))
    if time.time() >= info["expires"]:
        parser.error("expired")
    if not args.approve and not args.deny:
        print(json.dumps(info, indent=2, ensure_ascii=True))
        return
    if not args.deny and args.approve != info["digest"]:
        parser.error("digest mismatch")
    # Publish only a fully written ticket. A second decision must not replace it.
    import os
    import tempfile
    with tempfile.NamedTemporaryFile(dir=args.root, delete=False, mode="w", encoding="ascii") as token:
        token.write("denied" if args.deny else args.approve)
    try:
        os.link(token.name, args.root / (args.request_id + ".grant"))
    finally:
        Path(token.name).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
