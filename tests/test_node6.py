"""节点 6 截图 + 人审 + Agent 回退判断测试（离线，不调模型 / 不开客户端）。"""

from __future__ import annotations

import json
from pathlib import Path

from langgraph.types import Command

from chipflow.workflow import node6_review as n6

LCSC = "C42376977"


# ---------------------------------------------------------------------------
# 样例产物
# ---------------------------------------------------------------------------
def seed(tmp_path: Path, *, status: str = "ok", attempt: int = 1) -> dict:
    """造一份节点 5 报告 + 工程 + 设计快照，返回路径。"""
    project_dir = tmp_path / "node5" / LCSC / f"attempt_{attempt}"
    project_dir.mkdir(parents=True)
    (project_dir / "demo.eprj3").write_text("{}", encoding="utf-8")
    design_path = project_dir / "design.json"
    design_path.write_text(
        json.dumps({"name": "demo", "sch": {}}, ensure_ascii=False),
        encoding="utf-8",
    )
    report = {
        "lcsc": LCSC,
        "attempt": attempt,
        "status": status,
        "score": 100 if status == "ok" else 90,
        "threshold": 100,
        "gates": {
            "validate": {"errors": 0},
            "erc": {"errors": 0},
            "intent": {"errors": 0, "ran": True},
            "lint": {"errors": 0, "score": 100, "ok": True},
        },
        "findings": [],
        "redraw_suggestions": [],
        "design_path": str(design_path),
        "project_dir": str(project_dir),
        "eprj3": str(project_dir / "demo.eprj3"),
    }
    report_path = tmp_path / "node5" / LCSC / f"build_attempt_{attempt}.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False), encoding="utf-8"
    )
    return {
        "report_path": report_path,
        "report": report,
        "project_dir": project_dir,
        "design_path": design_path,
    }


class FakeScreenshoter:
    def __init__(self, *, ok: bool = True):
        self.ok = ok
        self.calls: list[tuple] = []

    def __call__(self, project_dir, screenshot_dir, base):
        self.calls.append((project_dir, screenshot_dir, base))
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        if not self.ok:
            return n6.ScreenshotRun(
                returncode=1,
                stdout="",
                stderr="client not running",
                files=[],
                attempts=2,
            )
        page = screenshot_dir / "P1.png"
        page.write_bytes(b"\x89PNG\r\n\x1a\n")
        return n6.ScreenshotRun(
            returncode=0,
            stdout="ok",
            stderr="",
            files=[str(page.resolve())],
            attempts=1,
        )


class FakeRunner:
    def __init__(self, *responses: str):
        self.responses = list(responses)
        self.calls: list[tuple] = []

    def __call__(self, system_prompt, user_prompt, work_dir):
        self.calls.append((system_prompt, user_prompt, work_dir))
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


def rollback_json(target: int = 4) -> str:
    return json.dumps(
        {
            "decision": "rollback",
            "target_node": target,
            "reason": "R1 与 D1 重叠，导线穿过符号",
            "instructions": "把 D1 右移 200 单位，重排 GND 导线",
            "issues": [
                {
                    "category": "geometry",
                    "detail": "器件重叠",
                    "evidence": "截图 P1 左上角",
                }
            ],
        },
        ensure_ascii=False,
    )


def state_for(tmp_path: Path, **extra) -> dict:
    paths = seed(tmp_path)
    state = {
        "lcsc": LCSC,
        "build_report_path": str(paths["report_path"]),
        "out_dir": str(tmp_path / "node6"),
    }
    state.update(extra)
    return state


# ---------------------------------------------------------------------------
# 报告 / 截图 / 人审包
# ---------------------------------------------------------------------------
class TestPrepare:
    def test_prepare_builds_review_packet(self, tmp_path):
        state = state_for(tmp_path)
        result = n6.prepare(state, screenshoter=FakeScreenshoter())
        assert result.get("status") != "failed"
        packet = result["review_packet"]
        assert packet["attempt"] == 1
        assert packet["score"] == 100
        assert packet["eprj3"].endswith(".eprj3")
        assert len(packet["screenshots"]) == 1
        review_dir = Path(packet["build_report_path"]).parent
        assert (review_dir / "review_packet.json").is_file()
        assert (review_dir / "build_report.json").is_file()
        assert (review_dir / "design.json").is_file()

    def test_prepare_refuses_non_ok_build(self, tmp_path):
        paths = seed(tmp_path, status="redraw")
        result = n6.prepare(
            {
                "lcsc": LCSC,
                "build_report_path": str(paths["report_path"]),
                "out_dir": str(tmp_path / "node6"),
            },
            screenshoter=FakeScreenshoter(),
        )
        assert result["status"] == "failed"
        assert "redraw" in result["error"]

    def test_prepare_reports_screenshot_failure(self, tmp_path):
        state = state_for(tmp_path)
        result = n6.prepare(state, screenshoter=FakeScreenshoter(ok=False))
        assert result["status"] == "failed"
        assert "截图失败" in result["error"]
        review_dir = tmp_path / "node6" / LCSC / "attempt_1"
        report = json.loads(
            (review_dir / "review_report.json").read_text(encoding="utf-8")
        )
        assert report["status"] == "failed"

    def test_latest_build_report_prefers_newest(self, tmp_path):
        seed(tmp_path, attempt=1)
        seed(tmp_path, attempt=2)
        path = n6.latest_build_report(tmp_path / "node5", LCSC)
        assert path.name == "build_attempt_2.json"


# ---------------------------------------------------------------------------
# 通过 / 回退判断
# ---------------------------------------------------------------------------
class TestDecisions:
    def _prepared_state(self, tmp_path) -> dict:
        state = state_for(tmp_path)
        prepared = n6.prepare(state, screenshoter=FakeScreenshoter())
        state.update(prepared)
        return state

    def test_approve_writes_deliverables(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "通过"
        result = n6.approve(state)
        assert result["status"] == "ok"
        report = result["review_report"]
        assert report["decision"] == "approved"
        assert report["approved_by_human"] is True
        assert report["deliverables"]["eprj3"].endswith(".eprj3")
        review_dir = Path(report["build_report_copy"]).parent
        assert (review_dir / "review_report.json").is_file()

    def test_judge_routes_geometry_to_node4(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "R1 和 D1 重叠了"
        result = n6.judge(state, runner=FakeRunner(rollback_json(4)))
        assert result["status"] == "rollback"
        report = result["review_report"]
        assert report["target_node"] == 4
        assert "D1" in report["instructions"]
        assert report["issues"][0]["category"] == "geometry"

    def test_judge_routes_selection_to_node3(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "R1 应该用 0603 基础库"
        result = n6.judge(state, runner=FakeRunner(rollback_json(3)))
        assert result["status"] == "rollback"
        assert result["review_report"]["target_node"] == 3

    def test_judge_retries_invalid_decision(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "重画一下"
        runner = FakeRunner(
            '{"decision": "rollback", "target_node": 4}', rollback_json(4)
        )
        result = n6.judge(state, runner=runner)
        assert result["status"] == "rollback"
        assert result["review_report"]["agent_attempts"] == 2
        assert len(runner.calls) == 2

    def test_judge_unparseable_twice_hands_to_human(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "再说"
        result = n6.judge(state, runner=FakeRunner("not json", "still not json"))
        assert result["status"] == "needs_human"
        assert result["review_report"]["agent_attempts"] == 2

    def test_judge_can_accept_explicit_approval(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "可以交付"
        result = n6.judge(
            state,
            runner=FakeRunner(
                '{"decision": "approved", "target_node": null, "reason": "人审通过"}'
            ),
        )
        assert result["status"] == "ok"
        assert result["review_report"]["decision"] == "approved"

    def test_judge_clarify_hands_to_human(self, tmp_path):
        state = self._prepared_state(tmp_path)
        state["human_feedback"] = "再优化一下"
        result = n6.judge(
            state,
            runner=FakeRunner(
                '{"decision": "clarify", "target_node": null, '
                '"clarify_question": "具体哪个器件或哪条网络有问题？"}'
            ),
        )
        assert result["status"] == "needs_human"
        assert "哪个器件" in result["error"]

    def test_empty_feedback_hands_to_human(self, tmp_path):
        state = self._prepared_state(tmp_path)
        result = n6.judge(state, runner=FakeRunner(rollback_json(4)))
        assert result["status"] == "needs_human"


# ---------------------------------------------------------------------------
# 解析 / 校验 / 图
# ---------------------------------------------------------------------------
class TestParsing:
    def test_parse_fenced_json(self):
        text = '解释\n```json\n{"decision": "approved", "target_node": null}\n```'
        parsed = n6.parse_agent_json(text)
        assert parsed["decision"] == "approved"

    def test_validate_decision_errors(self):
        errors = n6.validate_decision(
            {"decision": "rollback", "target_node": 9, "reason": "", "instructions": ""}
        )
        assert len(errors) >= 3

    def test_parse_human_answer(self):
        assert n6.parse_human_answer("p") == (True, "")
        assert n6.parse_human_answer("通过") == (True, "")
        assert n6.parse_human_answer("R1 重叠") == (False, "R1 重叠")
        assert n6.parse_human_answer({"approved": True}) == (True, "")


class TestGraph:
    def test_graph_approves_without_agent(self, tmp_path):
        state = state_for(tmp_path, approved=True)
        graph = n6.build_graph(screenshoter=FakeScreenshoter())
        config = {"configurable": {"thread_id": "node6-approve"}}
        result = graph.invoke(state, config)
        assert result["status"] == "ok"
        assert result["review_report"]["decision"] == "approved"

    def test_graph_feedback_goes_to_judge(self, tmp_path):
        state = state_for(tmp_path, human_feedback="R1 和 D1 重叠了")
        graph = n6.build_graph(
            screenshoter=FakeScreenshoter(), runner=FakeRunner(rollback_json(4))
        )
        config = {"configurable": {"thread_id": "node6-feedback"}}
        result = graph.invoke(state, config)
        assert result["status"] == "rollback"
        assert result["review_report"]["target_node"] == 4

    def test_graph_interrupt_then_resume_approves(self, tmp_path):
        state = state_for(tmp_path)
        graph = n6.build_graph(screenshoter=FakeScreenshoter())
        config = {"configurable": {"thread_id": "node6-test"}}
        interrupted = graph.invoke(state, config)
        assert interrupted.get("__interrupt__")
        resumed = graph.invoke(Command(resume="p"), config)
        assert resumed["status"] == "ok"
        assert resumed["review_report"]["decision"] == "approved"
