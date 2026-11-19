"""Tests for the SmartAssist doctor command helpers."""

import json
import stat

from smartassist.tools.doctor import collect_doctor_report, report_to_text


def _hook_settings():
    hooks = {}
    commands = {
        "UserPromptSubmit": ("smartassist-prompt-inject", None),
        "SessionStart": ("smartassist-session-start", "startup"),
        "PreToolUse": ("smartassist-commit-hook", "Bash|Edit|Write"),
        "PostToolUse": ("smartassist-show-lessons", "mcp__smartassist__rag_search"),
        "SessionEnd": ("smartassist-session-end", "other"),
    }
    for event, (command, matcher) in commands.items():
        entry = {"hooks": [{"type": "command", "command": command}]}
        if matcher:
            entry["matcher"] = matcher
        hooks[event] = [entry]
    return {"hooks": hooks}


def _install_fake_hook_commands(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    commands = [
        "smartassist-prompt-inject",
        "smartassist-session-start",
        "smartassist-session-end",
        "smartassist-commit-hook",
        "smartassist-show-lessons",
    ]
    for command in commands:
        path = bin_dir / command
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(bin_dir))
    return bin_dir


class TestDoctorReport:
    def test_collect_doctor_report_ready(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        _install_fake_hook_commands(tmp_path, monkeypatch)

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir(exist_ok=True)
        (claude_dir / "settings.json").write_text(json.dumps(_hook_settings()))

        project = tmp_path / "project"
        project.mkdir()
        (project / ".mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "smartassist": {
                            "command": "python",
                            "args": ["-m", "smartassist.mcp_server"],
                        }
                    }
                }
            )
        )
        data_dir = project / ".claude" / "smartassist"
        (data_dir / "data").mkdir(parents=True)
        (data_dir / "lancedb").mkdir()
        (data_dir / "data" / "feedback_log.jsonl").write_text("")
        (data_dir / "data" / "reliability_scores.json").write_text("{}")
        (data_dir / "data" / "vectorization_log.json").write_text(
            json.dumps({"total_vectorized": 0, "last_vectorization": None})
        )

        monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(data_dir))
        monkeypatch.chdir(project)
        report = collect_doctor_report()

        assert report["overall_status"] == "ready"
        assert all(check["status"] == "ok" for check in report["checks"])

    def test_collect_doctor_report_fails_when_hooks_missing(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        _install_fake_hook_commands(tmp_path, monkeypatch)

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir(exist_ok=True)
        (claude_dir / "settings.json").write_text("{}")
        (tmp_path / ".claude.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "smartassist": {
                            "command": "python",
                            "args": ["-m", "smartassist.mcp_server"],
                        }
                    }
                }
            )
        )

        project = tmp_path / "project"
        data_dir = project / ".claude" / "smartassist"
        (data_dir / "data").mkdir(parents=True)
        (data_dir / "lancedb").mkdir()
        (data_dir / "data" / "feedback_log.jsonl").write_text("")
        (data_dir / "data" / "reliability_scores.json").write_text("{}")
        (data_dir / "data" / "vectorization_log.json").write_text(
            json.dumps({"total_vectorized": 0, "last_vectorization": None})
        )

        monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(data_dir))
        monkeypatch.chdir(project)
        report = collect_doctor_report()

        assert report["overall_status"] == "fail"
        assert any(
            check["name"] == "Hooks" and check["status"] == "fail"
            for check in report["checks"]
        )

    def test_collect_doctor_report_fails_when_pretool_matcher_is_stale(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        _install_fake_hook_commands(tmp_path, monkeypatch)

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir(exist_ok=True)
        stale_settings = _hook_settings()
        stale_settings["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        (claude_dir / "settings.json").write_text(json.dumps(stale_settings))
        (tmp_path / ".claude.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "smartassist": {
                            "command": "python",
                            "args": ["-m", "smartassist.mcp_server"],
                        }
                    }
                }
            )
        )

        project = tmp_path / "project"
        data_dir = project / ".claude" / "smartassist"
        (data_dir / "data").mkdir(parents=True)
        (data_dir / "lancedb").mkdir()
        (data_dir / "data" / "feedback_log.jsonl").write_text("")
        (data_dir / "data" / "reliability_scores.json").write_text("{}")
        (data_dir / "data" / "vectorization_log.json").write_text(
            json.dumps({"total_vectorized": 0, "last_vectorization": None})
        )

        monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(data_dir))
        monkeypatch.chdir(project)
        report = collect_doctor_report()

        assert report["overall_status"] == "fail"
        assert any(
            check["name"] == "Hooks"
            and "Bash|Edit|Write" in check["detail"]
            for check in report["checks"]
        )

    def test_collect_doctor_report_fails_when_hook_commands_are_not_on_path(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("PATH", str(tmp_path / "missing-bin"))

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir(exist_ok=True)
        (claude_dir / "settings.json").write_text(json.dumps(_hook_settings()))

        project = tmp_path / "project"
        project.mkdir()
        (project / ".mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "smartassist": {
                            "command": "python",
                            "args": ["-m", "smartassist.mcp_server"],
                        }
                    }
                }
            )
        )
        data_dir = project / ".claude" / "smartassist"
        (data_dir / "data").mkdir(parents=True)
        (data_dir / "lancedb").mkdir()
        (data_dir / "data" / "feedback_log.jsonl").write_text("")
        (data_dir / "data" / "reliability_scores.json").write_text("{}")
        (data_dir / "data" / "vectorization_log.json").write_text(
            json.dumps({"total_vectorized": 0, "last_vectorization": None})
        )

        monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(data_dir))
        monkeypatch.chdir(project)
        report = collect_doctor_report()

        assert report["overall_status"] == "fail"
        assert any(
            check["name"] == "Hook commands" and check["status"] == "fail"
            for check in report["checks"]
        )


def test_absolute_hook_paths_count_as_registered():
    from smartassist.tools.doctor import _is_hook_command

    assert _is_hook_command("/venv/bin/smartassist-prompt-inject", "smartassist-prompt-inject")
    assert _is_hook_command("smartassist-prompt-inject", "smartassist-prompt-inject")
    assert not _is_hook_command("/venv/bin/other-prompt-inject", "smartassist-prompt-inject")


def test_text_report_explains_claude_scope_and_repair_without_changing_json():
    report = {
        "overall_status": "fail",
        "cwd": "/example/project",
        "home": "/example/home",
        "checks": [{"name": "Hooks", "status": "fail", "detail": "Missing hook registrations"}],
    }
    original = json.dumps(report, sort_keys=True)

    text = report_to_text(report)

    assert "Claude Code setup for this project" in text
    assert "/example/project" in text
    assert "smartassist setup in this project" in text
    assert "smartassist doctor again" in text
    assert "not a live agent connection" in text
    assert json.dumps(report, sort_keys=True) == original


def test_ready_text_report_requires_new_session_for_live_connection():
    report = {
        "overall_status": "ready",
        "cwd": "/example/project",
        "home": "/example/home",
        "checks": [{"name": "MCP registration", "status": "ok", "detail": ".mcp.json"}],
    }

    text = report_to_text(report)

    assert "Status: ready" in text
    assert "Start a new Claude Code session" in text
    assert "Run smartassist setup" not in text
