"""WSL: use a disposable EPRJ3 fixture to check the live UDS, Windows host and editor."""
import argparse
import base64
import hashlib
import json
import secrets
import socket
import time
from pathlib import Path
from cli_windows import project_archive

parser = argparse.ArgumentParser()
parser.add_argument("directory", type=Path, help="private agents directory of the test worker")
parser.add_argument("fixture", type=Path, help="disposable project folder")
parser.add_argument("--readonly", action="store_true")


def send(directory, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(75)
        sock.connect(str(directory / ".skills.sock"))
        sock.sendall(json.dumps(request).encode() + b"\n")
        packet = json.loads(sock.makefile("rb").readline(12 << 20))
        if packet.get("error"):
            raise RuntimeError(packet["error"])
        return packet


def exercise(directory, fixture, readonly):
    config = json.loads((directory / ".desktop.json").read_text())
    identity = dict(user=config["user"], space=config["space"], task=str(secrets.randbelow(10**17) + 1))

    def call(operation, blob=None, name="source.esch2", **body):
        packet = dict(identity, operation=operation, body=body)
        if blob:
            packet["artifact"] = dict(data=base64.b64encode(blob).decode(), name=name,
                                      sha256=hashlib.sha256(blob).hexdigest())
        ack = send(directory, packet)
        end = time.monotonic() + 200
        while time.monotonic() < end:
            status = send(directory, dict(identity, operation="cli_poll", request_id=ack["request_id"]))
            if status.get("reply"):
                reply = status["reply"]
                print(operation, reply["execution_state"], "ok", reply["ok"], "keys",
                      list(reply.get("value") or {})[:12] if isinstance(reply.get("value"), dict) else
                      type(reply.get("value")).__name__, flush=True)
                if operation == "cli_doc_external" and (reply.get("error") or {}).get("code") == "COMMAND_SPACE_NOT_READY":
                    print("Client has no extension API help in this render.", flush=True)
                    return reply
                if not reply["ok"]:
                    raise RuntimeError(str(reply.get("error"))[:280])
                return reply
            time.sleep(.2)
        raise TimeoutError(operation)

    ref = "cf_" + "a"*32 + "_" + "b"*32 + "_0"
    original = project_archive(fixture)
    try:
        detected = call("cli_detect", doctor=True)["value"]
        assert detected["cliCapable"] and detected["selectedMatchesConfig"] and detected["doctor"]
        assert "invoke" in call("cli_help", command="invoke")["value"]
        assert "session" in call("cli_search", query="session")["value"]
        assert "connected" in call("cli_doctor")["value"]
        call("cli_mode_query")
        call("cli_doc_api", search="SourcePrimitiveWire")
        call("cli_doc_api", class_name="SCH_SourcePrimitiveWire")
        method = call("cli_doc_api", class_name="SCH_SourcePrimitiveWire", method_name="add")
        assert "add" in json.dumps(method["value"])
        call("cli_doc_format", class_name="EStrokeStyle")
        # A standalone empty page with its own canvas. The EPRJ3 4.1.93 title block
        # in the init fixture references a missing image BLOB in CLI 4.1.126.
        lines = next(fixture.rglob("*.esch2")).read_bytes().splitlines()
        good = b"\n".join([next(x for x in lines if b'"docType":"SCH_PAGE"' in x),
                           next(x for x in reversed(lines) if b'"type":"META"' in x),
                           next(x for x in lines if b'"type":"CANVAS"' in x), b""])
        assert call("cli_format_validate", good, file=ref)["valid"]
        assert not call("cli_format_validate", b"invalid", file=ref)["valid"]
        raw_sheet = next(fixture.rglob("*.esch2")).read_bytes()
        title_block = call("cli_format_validate", raw_sheet, file=ref)
        if not title_block["valid"]:
            print("init template diagnostic", title_block["value"]["summary"], flush=True)
        if not readonly:
            for folder in [False, True]:
                opened = call("cli_open", original, name="Smoke Board.zip", path=ref, headless=True) if folder else call("cli_open", headless=True)
                sid = opened["sessionId"]
                assert sid in [r["sessionId"] for r in call("cli_session_list")["value"]]
                call("cli_functions", session=sid)
                call("cli_doc_external", session=sid)
                if folder:
                    source = b"return await eda.dmt_Pcb.getAllPcbsInfo();"
                    result = call("cli_invoke", source, name="read.js", code_file=ref, session=sid)
                    assert isinstance(result["value"], list) and result["value"]
                    result = call("cli_invoke", session=sid, code="return await eda.dmt_Schematic.getAllSchematicsInfo();")
                    assert isinstance(result["value"], list)
                    call("cli_doc_external", session=sid)
                call("cli_session_close", session=sid, destroy=True)
                assert not call("cli_session_list")["value"]
    finally:
        call("cli_finish")
        assert project_archive(fixture) == original
    print("CLI smoke passed, original fixture unchanged.")


if __name__ == "__main__":
    exercise(**vars(parser.parse_args()))
