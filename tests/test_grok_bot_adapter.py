import json
import sys

from smartassist import cli


def test_setup_grok_writes_shell_instructions(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cli._setup_grok()
    path = tmp_path / ".smartassist" / "grok-bot-instructions.md"
    text = path.read_text()
    assert "smartassist tool rag_search" in text
    assert "smartassist tool apply_feedback_protocol" in text


def test_setup_agent_accepts_grok(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_record_telemetry_event", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["smartassist", "setup-agent", "grok"])
    assert cli.cmd_setup_agent() == 0
    assert (tmp_path / ".smartassist" / "grok-bot-instructions.md").exists()


def test_tool_calls_mcp_function_with_json_args(monkeypatch, capsys):
    from smartassist import mcp_server

    calls = {}

    def fake_search(query, top_k=5, category=None):
        calls.update(query=query, top_k=top_k)
        return "ok"

    monkeypatch.setattr(mcp_server, "rag_search", fake_search)
    args = json.dumps({"query": "stale files", "top_k": 2})
    monkeypatch.setattr(sys, "argv", ["smartassist", "tool", "rag_search", "--args", args])
    assert cli.cmd_tool() == 0
    assert calls == {"query": "stale files", "top_k": 2}
    assert capsys.readouterr().out.strip() == "ok"


def test_tool_rejects_unknown_tool_and_bad_json(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["smartassist", "tool", "rm_everything"])
    assert cli.cmd_tool() == 1
    monkeypatch.setattr(sys, "argv", ["smartassist", "tool", "rag_search", "--args", "{bad"])
    assert cli.cmd_tool() == 1


def test_tool_list_names_every_tool(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["smartassist", "tool", "--list"])
    assert cli.cmd_tool() == 0
    out = capsys.readouterr().out
    for name in cli.TOOL_NAMES:
        assert name in out
