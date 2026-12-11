@echo off
REM Wrapper around the LangGraph CLI for Windows.
REM
REM Why this file exists:
REM   1. The Windows console defaults to code page 936 (GBK), while the
REM      langgraph CLI prints emoji, which raises UnicodeEncodeError.
REM      PYTHONUTF8=1 forces Python to use UTF-8 for stdio.
REM   2. It always runs from the repo root, so langgraph.json is found.
REM
REM Usage:
REM   scripts\langgraph.cmd validate
REM   scripts\langgraph.cmd dev --no-browser --no-reload --port 2024

setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
uv run langgraph %*
exit /b %ERRORLEVEL%
