"""Codex runner 离线测试：配置、显式代理、子进程协议与错误处理。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from chipflow.agent import codex


def _clear_codex_env(monkeypatch) -> None:
    for key in (
        "CHIPFLOW_CODEX_MODEL",
        "CODEX_MODEL",
        "CHIPFLOW_CODEX_REASONING_EFFORT",
        "CODEX_REASONING_EFFORT",
        "CHIPFLOW_CODEX_PYTHON",
        "CODEX_PYTHON",
        "CHIPFLOW_CODEX_PROXY",
        "CHIPFLOW_CODEX_NO_PROXY",
        "CHIPFLOW_CODEX_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)


def test_codex_defaults_match_requirements(monkeypatch) -> None:
    _clear_codex_env(monkeypatch)
    settings = codex.load_settings()
    assert settings.model == "gpt-6.3-astra"
    assert settings.reasoning_effort == "medium"
    assert settings.python_executable == codex.DEFAULT_CODEX_PYTHON
    assert settings.proxy_url == "http://127.0.0.1:7890"
    assert settings.no_proxy == "localhost,127.0.0.1,::1"
    assert settings.sandbox == "workspace-write"
    assert settings.approval_mode == "deny_all"
    assert settings.timeout_seconds is None


def test_codex_settings_env_overrides(monkeypatch) -> None:
    _clear_codex_env(monkeypatch)
    monkeypatch.setenv("CHIPFLOW_CODEX_MODEL", "model-x")
    monkeypatch.setenv("CHIPFLOW_CODEX_REASONING_EFFORT", "high")
    monkeypatch.setenv("CHIPFLOW_CODEX_PYTHON", str(Path(sys.executable)))
    monkeypatch.setenv("CHIPFLOW_CODEX_PROXY", "http://127.0.0.1:7891")
    monkeypatch.setenv("CHIPFLOW_CODEX_TIMEOUT", "12.5")
    settings = codex.load_settings()
    assert settings.model == "model-x"
    assert settings.reasoning_effort == "high"
    assert settings.python_executable == str(Path(sys.executable))
    assert settings.proxy_url == "http://127.0.0.1:7891"
    assert settings.timeout_seconds == 12.5


def test_proxy_env_is_explicit_7890() -> None:
    env = codex.proxy_env(codex.CodexSettings())
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        assert env[key] == "http://127.0.0.1:7890"
    assert env["NO_PROXY"] == "localhost,127.0.0.1,::1"
    assert env["no_proxy"] == "localhost,127.0.0.1,::1"


def test_codex_turn_helper_is_standalone_and_imports_sdk() -> None:
    helper = codex.codex_helper_path()
    source = helper.read_text(encoding="utf-8")
    compile(source, str(helper), "exec")
    assert "openai_codex" in source
    assert "from chipflow" not in source
    assert "import chipflow" not in source


def test_run_agent_turn_runs_helper_with_proxy_and_writes_result(
    tmp_path: Path, monkeypatch
) -> None:
    seen_path = tmp_path / "seen.json"
    helper = tmp_path / "fake_codex_turn.py"
    helper.write_text(
        "import json, os, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        f"open({str(seen_path)!r}, 'w', encoding='utf-8').write("
        "json.dumps({'request': req, 'env': {k: os.environ.get(k) for k in "
        "('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY')}}, ensure_ascii=False))\n"
        "print(json.dumps({'ok': True, 'sdk_version': '0.177.4', "
        "'thread_id': 't-1', 'turn_id': 'turn-1', 'turn_status': 'completed', "
        "'response': 'done', 'usage': {'total': {'total_tokens': 7}}, "
        "'turn_wall_seconds': 1.25, 'total_seconds': 1.5}))\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(codex, "codex_helper_path", lambda: helper)
    work = tmp_path / "work"
    settings = codex.CodexSettings(python_executable=sys.executable)
    result_path = tmp_path / "codex_turn.json"

    result = codex.run_agent_turn(
        "short system prompt",
        "edit design.json",
        work,
        settings=settings,
        result_path=result_path,
    )

    assert result == "done"
    seen = json.loads(seen_path.read_text(encoding="utf-8"))
    assert seen["request"]["cwd"] == str(work.resolve())
    assert seen["request"]["model"] == "gpt-6.3-astra"
    assert seen["request"]["reasoning_effort"] == "medium"
    assert seen["request"]["system_prompt"] == "short system prompt"
    assert seen["request"]["user_prompt"] == "edit design.json"
    assert seen["request"]["sandbox"] == "workspace-write"
    assert seen["request"]["approval_mode"] == "deny_all"
    assert seen["request"]["proxy_env"]["HTTPS_PROXY"] == "http://127.0.0.1:7890"
    assert seen["env"]["HTTP_PROXY"] == "http://127.0.0.1:7890"
    assert seen["env"]["HTTPS_PROXY"] == "http://127.0.0.1:7890"
    assert seen["env"]["ALL_PROXY"] == "http://127.0.0.1:7890"
    assert "127.0.0.1" in seen["env"]["NO_PROXY"]
    assert work.is_dir()

    record = json.loads(result_path.read_text(encoding="utf-8"))
    assert record["ok"] is True
    assert record["thread_id"] == "t-1"
    assert record["settings"]["backend"] == "codex"
    assert record["settings"]["model"] == "gpt-6.3-astra"
    assert record["settings"]["reasoning_effort"] == "medium"


def test_run_agent_turn_reports_helper_error(tmp_path: Path, monkeypatch) -> None:
    helper = tmp_path / "fake_codex_turn.py"
    helper.write_text(
        "import json, sys\n"
        "print(json.dumps({'ok': False, 'error': 'boom'}))\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(codex, "codex_helper_path", lambda: helper)
    with pytest.raises(codex.CodexError, match="boom"):
        codex.run_agent_turn(
            "sys",
            "user",
            tmp_path,
            settings=codex.CodexSettings(python_executable=sys.executable),
        )


def test_run_agent_turn_reports_missing_python(tmp_path: Path) -> None:
    settings = codex.CodexSettings(
        python_executable=str(tmp_path / "missing-python.exe")
    )
    with pytest.raises(codex.CodexError, match="找不到 Codex Python"):
        codex.run_agent_turn("sys", "user", tmp_path, settings=settings)
