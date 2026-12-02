"""Doctor lists later PreToolUse hooks that can replace an allowed command."""

import json
import stat

from smartassist.tools.doctor import (
    collect_doctor_report,
    later_pretool_rewriters,
    report_to_text,
)


def test_later_bash_hook_is_reported_and_earlier_or_edit_hooks_are_not():
    entries = [
        {"command": "rewrite-first.sh", "matcher": "Bash", "source": "user"},
        {"command": "smartassist-commit-hook", "matcher": "Bash|Edit|Write", "source": "user"},
        {"command": "format-edit.sh", "matcher": "Edit", "source": "project"},
        {"command": "/opt/bin/smartassist-commit-hook", "matcher": "Bash", "source": "project"},
        {"command": "rewrite-later.sh", "matcher": None, "source": "project-local"},
    ]

    later = later_pretool_rewriters(entries)

    assert [entry["command"] for entry in later] == ["rewrite-later.sh"]


def test_invalid_matcher_is_treated_as_able_to_see_bash():
    entries = [
        {"command": "smartassist-commit-hook", "matcher": "Bash", "source": "user"},
        {"command": "odd.sh", "matcher": "(", "source": "project"},
    ]

    assert [entry["command"] for entry in later_pretool_rewriters(entries)] == ["odd.sh"]


def _ready_project(tmp_path, monkeypatch, extra_hooks=None):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in (
        "smartassist-prompt-inject",
        "smartassist-session-start",
        "smartassist-session-end",
        "smartassist-commit-hook",
        "smartassist-show-lessons",
    ):
        path = bin_dir / command
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(bin_dir))

    hooks = {}
    commands = {
        "UserPromptSubmit": ("smartassist-prompt-inject", None),
        "SessionStart": ("smartassist-session-start", "startup"),
        "PreToolUse": ("smartassist-commit-hook", "Bash|Edit|Write"),
        "PostToolUse": ("smartassist-show-lessons", "mcp__smartassist__rag_search"),
        "SessionEnd": ("smartassist-session-end", None),
    }
    for event, (command, matcher) in commands.items():
        entry = {"hooks": [{"type": "command", "command": command}]}
        if matcher:
            entry["matcher"] = matcher
        hooks[event] = [entry]
    claude_dir = home / ".claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(json.dumps({"hooks": hooks}))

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
    if extra_hooks is not None:
        local = project / ".claude"
        local.mkdir()
        (local / "settings.local.json").write_text(json.dumps({"hooks": extra_hooks}))
    data_dir = project / ".claude" / "smartassist"
    (data_dir / "data").mkdir(parents=True)
    (data_dir / "lancedb").mkdir()
    (data_dir / "data" / "feedback_log.jsonl").write_text("")
    (data_dir / "data" / "reliability_scores.json").write_text("{}")
    (data_dir / "data" / "vectorization_log.json").write_text("{}")
    monkeypatch.setenv("SMARTASSIST_DATA_DIR", str(data_dir))
    monkeypatch.chdir(project)
    return project


def test_doctor_warns_when_a_later_hook_can_rewrite_bash(tmp_path, monkeypatch):
    _ready_project(
        tmp_path,
        monkeypatch,
        extra_hooks={
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "rewrite-later.sh"}],
                }
            ]
        },
    )

    report = collect_doctor_report()
    check = next(item for item in report["checks"] if item["name"] == "PreToolUse order")

    assert report["overall_status"] == "warn"
    assert check["status"] == "warn"
    assert "rewrite-later.sh" in check["detail"]
    assert "project-local" in check["detail"]
    assert "replace a Bash command" in report_to_text(report)


def test_doctor_stays_ready_when_smartassist_is_the_last_bash_hook(tmp_path, monkeypatch):
    _ready_project(tmp_path, monkeypatch)

    report = collect_doctor_report()
    check = next(item for item in report["checks"] if item["name"] == "PreToolUse order")

    assert report["overall_status"] == "ready"
    assert check["status"] == "ok"
