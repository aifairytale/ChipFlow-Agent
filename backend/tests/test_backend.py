"""Offline checks. No login, customer directory, API call or agent execution required."""

import asyncio
import datetime
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "coze"))

from agent import Cancelled, JobError, check, inventory_context, parse_review  # noqa: E402
from coze.workflow import AGENT, MODEL, STOCK, graph  # noqa: E402
from eda import circuit, rules  # noqa: E402
from eda.build import requests_for, validate  # noqa: E402

BADGE = (BACKEND / "fixtures/badge.txt").read_text(encoding="utf8").strip()
DIVIDER = (BACKEND / "fixtures/divider.txt").read_text(encoding="utf8").strip()


def code_node(node_id, **params):
    namespace = {"Args": dict, "Output": dict}
    if node_id == "legacy-verify":
        source = (BACKEND / "coze/verify.py").read_text("utf8")
    else:
        node = next(n for n in graph()["nodes"] if n["id"] == node_id)
        source = node["data"]["inputs"]["code"]
    exec(compile(source, node_id, "exec"), namespace)
    return asyncio.run(namespace["main"](SimpleNamespace(params=params)))


class CanvasTests(unittest.TestCase):
    def test_graph(self):
        data = graph()
        nodes = {v["id"]: v for v in data["nodes"]}
        self.assertEqual(len(nodes), 12)
        self.assertEqual(sum(n["type"] == "31" for n in nodes.values()), 6)
        self.assertEqual(len(data["edges"]), 5)
        self.assertEqual([n["type"] for n in list(nodes.values())[:6]], ["1", "3", "5", "5", "905", "2"])
        for node in nodes.values():
            inputs = node["data"].get("inputs", {})
            for p in inputs.get("inputParameters", []):
                source = p["input"]["value"]["content"]
                self.assertIn(
                    source["name"], [x["name"] for x in nodes[source["blockID"]]["data"]["outputs"]]
                )
            if node["type"] == "5":
                compile(inputs["code"], "<canvas>", "exec")
        params = nodes[MODEL]["data"]["inputs"]["llmParam"]
        for p in params:
            x = p["input"]["value"]["content"]
            self.assertIsInstance(x, bool if p["name"] == "enableChatHistory" else str)
        self.assertNotIn("from eda.", nodes[STOCK]["data"]["inputs"]["code"])
        self.assertEqual(nodes[AGENT]["type"], "905")
        self.assertNotIn("code", nodes[AGENT]["data"]["inputs"])
        self.assertNotIn("language", nodes[AGENT]["data"]["inputs"])

    def test_a2a_binding(self):
        resource = "a" * 32
        agent = next(n for n in graph(resource=resource)["nodes"] if n["id"] == AGENT)
        self.assertEqual(agent["data"]["inputs"]["externalAgentId"], resource)
        self.assertEqual([o["name"] for o in agent["data"]["outputs"]], ["text", "task_id", "status"])
        self.assertEqual(json.loads(code_node("140001", input="测试")["task"]), {"input": "测试"})
        with self.assertRaises(ValueError):
            graph(resource="not-an-id")

    def test_matching(self):
        self.assertTrue(rules.matches(BADGE))
        self.assertTrue(rules.matches(BADGE.replace("I²C", "I2C")))
        for alt in (
            DIVIDER,
            BADGE.replace("96.5", "97.5"),
            BADGE.replace("0402", "0603"),
            BADGE.replace("CH32V203C8T6", "CH32V003"),
            BADGE.replace("32×8", "16×16"),
        ):
            self.assertFalse(rules.matches(alt))

    def test_gate_never_trusts_model_text(self):
        ident = "c" * 32
        digest = hashlib.sha256(BADGE.encode()).hexdigest()
        payload = dict(
            input=BADGE,
            task_id=ident,
            state="completed",
            inventory=json.dumps(
                dict(
                    scope="test",
                    checked_at="test",
                    badge=True,
                    input_hash=digest,
                    roles={
                        "DRIVER": dict(
                            selected="",
                            qty=2,
                            candidates=[dict(code="C5444737", stock=0, available="out")],
                        )
                    },
                )
            ),
        )
        a = dict(
            id=ident,
            agent="codex",
            summary="passed",
            input_hash=digest,
            artifacts=[".runtime/runs/" + ident + "/manifest.json"],
            eda={"plan_passed": True},
        )
        out = code_node("legacy-verify", artifact=json.dumps(a), **payload)
        self.assertEqual(out["status"], "needs_human")
        self.assertIn("DRIVER", out["issues"])
        for invalid in [dict(id="e" * 32), dict(input_hash="0" * 64), dict(artifacts=["../../outside"])]:
            with self.assertRaises(ValueError):
                code_node("legacy-verify", artifact=json.dumps({**a, **invalid}), **payload)

    def test_inventory_requires_detail_and_live_count(self):
        class Client:
            def __init__(self, **kwargs):
                self.cookies = {}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return None

            async def get(self, url):
                sku = url.split("/")[-1].split(".")[0]
                doc = {
                    "componentCode": "C9999" if sku == "C2222" else sku,
                    "componentModel": "example",
                    "stockNum": 999999,
                }
                page = {"props": {"pageProps": {"goodsDetailVO": doc}}}
                return SimpleNamespace(
                    raise_for_status=lambda: None,
                    text='<script id="__NEXT_DATA__">' + json.dumps(page) + "</script>",
                )

            async def post(self, url, headers, json):
                sku = json["componentCode"]
                item = dict(componentCode=sku, stockNum={"C1111": 0, "C3333": 2}.get(sku))
                return SimpleNamespace(
                    raise_for_status=lambda: None,
                    json=lambda: dict(code=200, data=dict(componentGoodsDetailVO=item)),
                )

        with patch.dict(
            sys.modules,
            httpx=SimpleNamespace(AsyncClient=Client, HTTPError=OSError, CookieConflict=ValueError),
        ):
            out = code_node(STOCK, input="物料C1111，C2222，C3333，C4444")
        items = json.loads(out["inventory"])["roles"]
        self.assertEqual(
            [x["candidates"][0]["available"] for x in items.values()],
            ["out", "unknown", "in", "unknown"],
        )
        self.assertEqual(items["C3333"]["selected"], "C3333")

    def test_stale_stock_cannot_select_a_part(self):
        class Offline:
            def __init__(self, **_):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return None

            async def get(self, url):
                return SimpleNamespace(raise_for_status=lambda: None, text="no product data")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, CHIPFLOW_TASK_DIR=tmp),
            patch.dict(
                sys.modules,
                httpx=SimpleNamespace(AsyncClient=Offline, HTTPError=OSError, CookieConflict=ValueError),
            ),
        ):
            record = dict(
                code="C1111",
                model="test",
                stock=42,
                available="in",
                url="https://www.jlc-smt.com/lcsc/detail/C1111.html",
            )
            for age in (1, 3600):
                record["checked_at"] = (
                    datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=age)
                ).isoformat()
                (Path(tmp) / "C1111.stock").write_text(json.dumps(record))
                role = json.loads(code_node(STOCK, input="C1111")["inventory"])["roles"]["C1111"]
                candidate = role["candidates"][0]
                if age < 600:
                    self.assertTrue(candidate["cached"])
                    self.assertEqual(role["selected"], "C1111")
                else:
                    self.assertIsNone(candidate["stock"])
                    self.assertEqual(candidate["previous"]["stock"], 42)
                    self.assertEqual(role["selected"], "")

    def test_stock_count_is_distinct_from_query_minimum(self):
        role = dict(qty=1, selected="C25744", candidates=[dict(code="C25744", stock=2301)])
        stock = dict(roles={"C25744": role}, badge=False)
        evidence = inventory_context(stock)["C25744"]
        self.assertIsNone(evidence["required_per_board"])
        self.assertEqual(evidence["observed_stock_by_lcsc"]["C25744"], 2301)

    def test_stock_only_recheck_matches_original_bom(self):
        import deploy

        claim = "voltage divider"
        task = "b" * 32
        digest = hashlib.sha256(claim.encode()).hexdigest()

        class Client:
            scope = {}

            def call(self, method, **kwargs):
                self.method = method
                self.node = kwargs["node_id"]
                return {"execute_id": "123"}

            def process(self, wf, execution):
                evidence = {
                    "input_hash": digest,
                    "roles": {
                        "R": {
                            "candidates": [
                                {"code": "C25744", "stock": 1},
                                {"code": "C9999", "stock": 300},
                            ]
                        }
                    },
                }
                return {
                    "executeStatus": 2,
                    "nodeResults": [
                        dict(
                            nodeId=STOCK,
                            nodeStatus=3,
                            output=json.dumps(dict(inventory=json.dumps(evidence))),
                        )
                    ],
                }

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(deploy, "RUNTIME", Path(directory)),
            patch("builtins.print"),
        ):
            client = Client()
            folder = deploy.RUNTIME / "runs" / task
            folder.mkdir(parents=True)
            data = {
                "bom.csv": "Role,LCSC,Qty\nR,C25744,2\n",
                "requirements.json": json.dumps({"input": claim}),
                "design.json": "{}",
            }
            for filename, content in data.items():
                (folder / filename).write_bytes(content.encode())
            m = dict(
                id=task,
                input_hash=digest,
                sha256={k: hashlib.sha256(v.encode()).hexdigest() for k, v in data.items()},
            )
            (folder / "manifest.json").write_text(json.dumps(m))
            deploy.recheck(client, "987", task)
            result = json.loads((deploy.RUNTIME / "reviews" / f"stock-{task}-123.json").read_text())
            self.assertEqual(client.method, "nodeDebug")
            self.assertEqual(client.node, STOCK)
            self.assertEqual(result["rows"]["R"]["status"], "insufficient")
            (folder / "design.json").write_text("modified")
            with self.assertRaises(ValueError):
                deploy.recheck(client, "987", task)

    def test_agent_contract(self):
        obj = dict(i2c1="PB6/PB7", issues=[], summary="review")
        self.assertEqual(parse_review(json.dumps(obj), True), obj)
        for bad in (
            "not json",
            json.dumps({**obj, "i2c1": "cmd"}),
            json.dumps({**obj, "issues": "none"}),
        ):
            with self.assertRaises(JobError):
                parse_review(bad, True)
        with tempfile.TemporaryDirectory() as tmp:
            stop = Path(tmp) / "stop"
            with self.assertRaises(Cancelled):
                check(stop, time.time() - 1)
            stop.touch()
            with self.assertRaises(Cancelled):
                check(stop, time.time() + 5)

    def test_inventory_draft_and_reject_invalid_id(self):
        stock = {"roles": {"DRIVER": dict(selected="", candidates=[{"code": "C5444737"}])}}
        self.assertEqual(requests_for(stock), [{"key": "DRIVER", "lcsc": "C5444737"}])
        with self.assertRaises(JobError):
            validate([], requests_for(stock))
        stock["roles"]["DRIVER"]["selected"] = "C1234;echo"
        with self.assertRaises(JobError):
            requests_for(stock)

    def test_export_reopens_only_the_verified_copy(self):
        import review_bundle

        class Entries:
            def read(self, key):
                return b"content"

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(review_bundle, "RUNTIME", Path(directory)),
            patch.object(review_bundle.subprocess, "run") as run,
        ):
            review_bundle.check_copy(Entries(), ["easyeda/board.eprj3", "design.json"])
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertTrue(call.kwargs["check"])
                self.assertEqual(Path(call.kwargs["cwd"]).parent, Path(directory))
                self.assertFalse(Path(call.kwargs["cwd"]).exists())
            with self.assertRaises(ValueError):
                review_bundle.check_copy(Entries(), ["../other.eprj3"])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_small_circuit(self):
        data = {
            "C1234": {
                "name": "Resistor",
                "symbol": {
                    "pins": [
                        dict(pinNumber="1", x=-5, y=0, side="left"),
                        dict(pinNumber="2", x=5, y=0, side="right"),
                    ]
                },
            }
        }
        part = dict(id="R1", lcsc="C1234", at_mm=[12, 5, 0], pins={"1": "VIN", "2": "MID"})
        spec = dict(width_mm=30, height_mm=20, layers=2, parts=[part])
        source, roles = circuit.design(data, spec)
        self.assertEqual(roles, {"R1": "C1234"})
        self.assertEqual(len(source["sch"]["wires"]), 2)
        for invalid in [dict(pins={"1": "VIN", "9": "MID"}), dict(at_mm=[40, 1, 0]), dict(id="../test")]:
            with self.assertRaises(ValueError):
                circuit.design(data, {**spec, "parts": [{**part, **invalid}]})


if __name__ == "__main__":
    unittest.main()
