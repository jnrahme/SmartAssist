"""Wrappers and git global options must not sneak a blocked command past the gate."""

import pytest

from smartassist.gates import evaluate_pretool_gate


def _decision(command, storage):
    return evaluate_pretool_gate("Bash", {"command": command}, storage_path=storage)


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin HEAD",
        "sudo git push --force",
        "sudo -u root git push --force origin",
        "FOO=bar git push --force",
        "env FOO=bar git push --force",
        "command git push -f origin",
        "git -C /repo push --force",
        "git -C /repo --no-pager push --force origin",
        "git --git-dir=/repo push --force",
        "/usr/bin/git push --force",
        'bash -lc "git push --force origin"',
        "sh -c 'git status && git push --force'",
        "git push origin +main",
        "git push origin HEAD:refs/heads/main --force-with-lease",
    ],
)
def test_force_push_is_denied_through_wrappers(set_data_dir, command):
    decision = _decision(command, set_data_dir / "data")

    assert decision is not None
    assert decision.action == "deny"
    assert decision.gate_id == "deny-force-push"


@pytest.mark.parametrize(
    "command",
    [
        'echo "git push --force origin"',
        "git -C /repo status",
        "git --no-pager status",
        "git push origin feature/safe",
        "bash -lc 'echo git push --force'",
        "sudo git status",
    ],
)
def test_lookalike_commands_are_not_force_pushes(set_data_dir, command):
    assert _decision(command, set_data_dir / "data") is None


def test_git_global_options_do_not_hide_a_lockfile_reset(set_data_dir):
    decision = _decision("git -C /repo checkout -- package-lock.json", set_data_dir / "data")

    assert decision is not None
    assert decision.action == "ask"
    assert decision.gate_id == "ask-lockfile-reset"


def test_git_global_options_do_not_hide_a_protected_branch_push(set_data_dir):
    decision = _decision("sudo git -C /repo push origin main", set_data_dir / "data")

    assert decision is not None
    assert decision.action == "ask"
    assert decision.gate_id == "ask-protected-branch-push"
