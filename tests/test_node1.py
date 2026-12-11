"""节点 1 的图与 CLI 测试（离线）。"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from langgraph.types import Command

from chipflow.workflow import datasheet as ds
from chipflow.workflow import node1


def _fake_downloader(work_dir: Path):
    def fake(lcsc: str, out_dir: Path) -> ds.Datasheet:
        target = Path(out_dir) / lcsc
        target.mkdir(parents=True, exist_ok=True)
        pdf = target / "datasheet.pdf"
        pdf.write_bytes(b"%PDF-1.7\n" + b"x" * 2048)
        return ds.Datasheet(
            lcsc=lcsc,
            path=str(pdf),
            sha256="a" * 64,
            bytes=2056,
            source_page="https://item.szlcsc.com/datasheet/T/1.html",
            pdf_url="https://atta.szlcsc.com/upload/public/pdf/source/1.pdf",
            fetched_at="2026-12-11T20:00:00+08:00",
        )

    return fake


def _config(thread: str = "t1") -> dict:
    return {"configurable": {"thread_id": thread}}


def test_missing_lcsc_interrupts_then_resume_downloads(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    state = graph.invoke(
        {"requirement": "做一个 12V 转 5V 2A 的 DCDC", "work_dir": str(tmp_path)},
        _config(),
    )
    assert state["status"] == "need_lcsc"
    assert state["__interrupt__"][0].value["kind"] == "lcsc_required"

    state = graph.invoke(Command(resume="C42376977"), _config())
    assert state["status"] == "ok"
    assert state["lcsc"] == "C42376977"
    assert Path(state["datasheet"]["path"]).is_file()
    assert Path(state["requirement_path"]).is_file()


def test_lcsc_in_requirement_text_skips_interrupt(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    state = graph.invoke(
        {"requirement": "12V 转 5V 2A，芯片 C42376977", "work_dir": str(tmp_path)},
        _config(),
    )
    assert state["status"] == "ok"
    assert state["lcsc"] == "C42376977"
    assert "__interrupt__" not in state


def test_explicit_lcsc_argument(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    state = graph.invoke(
        {"requirement": "12V 转 5V", "lcsc": "c7950", "work_dir": str(tmp_path)},
        _config(),
    )
    assert state["status"] == "ok"
    assert state["lcsc"] == "C7950"


def test_retries_lcsc_three_times_then_raises(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    config = _config("t2")
    graph.invoke(
        {"requirement": "12V 转 5V", "work_dir": str(tmp_path)}, config
    )
    for _ in range(node1.MAX_LCSC_ATTEMPTS - 1):
        state = graph.invoke(Command(resume="还是没给编号"), config)
        assert state["status"] == "need_lcsc"

    with pytest.raises(ds.MissingLcscError):
        graph.invoke(Command(resume=""), config)


def test_requirement_file_keeps_raw_input(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    requirement = "12V 转 5V 2A，芯片 C42376977"
    state = graph.invoke(
        {"requirement": requirement, "work_dir": str(tmp_path)}, _config()
    )
    payload = json.loads(Path(state["requirement_path"]).read_text(encoding="utf-8"))
    assert payload["requirement"] == requirement
    assert payload["lcsc"] == "C42376977"
    assert payload["captured_at"]


def test_cli_prompts_for_lcsc_and_succeeds(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    out, err = io.StringIO(), io.StringIO()
    answers = iter(["C42376977"])

    code = node1._run_cli(
        "做一个 12V 转 5V 2A 的 DCDC",
        "",
        str(tmp_path),
        ask=lambda _prompt: next(answers),
        out=out,
        err=err,
        node_graph=graph,
    )

    assert code == 0
    assert "数据手册已就绪" in out.getvalue()
    assert "C42376977" in out.getvalue()
    assert err.getvalue() == ""


def test_cli_returns_one_when_pdf_download_fails(tmp_path: Path) -> None:
    def failing(lcsc: str, out_dir: Path) -> ds.Datasheet:
        raise ds.NoPdfError("数据手册页里没有可用的 PDF")

    graph = node1.build_graph(downloader=failing)
    out, err = io.StringIO(), io.StringIO()
    code = node1._run_cli(
        "12V 转 5V，芯片 C42376977",
        "",
        str(tmp_path),
        out=out,
        err=err,
        node_graph=graph,
    )
    assert code == 1
    assert "PDF 下载失败" in err.getvalue()
    assert "没有可用的 PDF" in err.getvalue()
    # 需求在下载前就已留档，下载失败也不会丢。
    assert (tmp_path / "C42376977" / "requirement.json").is_file()


def test_cli_returns_one_after_lcsc_retries_exhausted(tmp_path: Path) -> None:
    graph = node1.build_graph(downloader=_fake_downloader(tmp_path))
    out, err = io.StringIO(), io.StringIO()
    calls = {"n": 0}

    def never_valid(_prompt: str) -> str:
        calls["n"] += 1
        return ""

    code = node1._run_cli(
        "12V 转 5V",
        "",
        str(tmp_path),
        ask=never_valid,
        out=out,
        err=err,
        node_graph=graph,
    )
    assert code == 1
    assert calls["n"] == node1.MAX_LCSC_ATTEMPTS
    assert "失败" in err.getvalue()
