"""Hook failures are recorded instead of disappearing."""

import subprocess

from smartassist.hook_errors import record_hook_error
from smartassist.hooks import commit_hook
from smartassist.hooks.session_start import format_lessons_for_session
from smartassist.tools.doctor import _collect_hook_error_status


def test_record_hook_error_is_visible_to_doctor(set_data_dir):
    record_hook_error("prompt_inject", "thompson_rerank", RuntimeError("rank failed"))

    check = _collect_hook_error_status()

    assert check["status"] == "warn"
    assert "thompson_rerank" in check["detail"]
    assert "RuntimeError" in check["detail"]
    assert "rank failed" in check["detail"]


def test_a_missing_git_repo_stays_quiet(monkeypatch, set_data_dir):
    def missing(*_args, **_kwargs):
        raise subprocess.CalledProcessError(128, ["git"])

    monkeypatch.setattr(commit_hook.subprocess, "check_output", missing)

    assert commit_hook.get_last_commit_info() is None
    assert not (set_data_dir / "data" / "hook_errors.log").exists()


def test_an_unexpected_commit_hook_failure_is_recorded(monkeypatch, set_data_dir):
    def exploded(*_args, **_kwargs):
        raise RuntimeError("git exploded")

    monkeypatch.setattr(commit_hook.subprocess, "check_output", exploded)

    assert commit_hook.get_last_commit_info() is None
    text = (set_data_dir / "data" / "hook_errors.log").read_text()
    assert "commit_hook get_last_commit_info: RuntimeError: git exploded" in text


def test_session_start_still_returns_the_protocol_when_the_pack_fails(monkeypatch, set_data_dir):
    def boom(*_args, **_kwargs):
        raise RuntimeError("pack broke")

    monkeypatch.setattr("smartassist.hooks.session_start.ensure_boundary_pack", boom)

    text = format_lessons_for_session()

    assert "SMARTASSIST FEEDBACK PROTOCOL" in text
    log = (set_data_dir / "data" / "hook_errors.log").read_text()
    assert "session_start format_lessons: RuntimeError: pack broke" in log
