"""Credential files and private keys are stopped before the tool runs."""

import pytest

from smartassist.gates import evaluate_pretool_gate

PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"


def _decision(tool, payload, storage):
    return evaluate_pretool_gate(tool, payload, storage_path=storage)


@pytest.mark.parametrize(
    "tool,payload",
    [
        ("Write", {"file_path": "deploy/id_ed25519", "content": "not-the-key"}),
        ("Edit", {"file_path": "/home/dev/.aws/credentials", "new_string": "x"}),
        ("Bash", {"command": "echo token >> ~/.npmrc"}),
        ("Bash", {"command": "cat ~/.ssh/id_rsa"}),
        ("Bash", {"command": "cp ./secrets/app.pem /tmp/app.pem"}),
    ],
)
def test_credential_paths_ask_before_they_run(set_data_dir, tool, payload):
    decision = _decision(tool, payload, set_data_dir / "data")

    assert decision is not None
    assert decision.action == "ask"
    assert decision.gate_id == "ask-credential-file"


def test_private_key_material_is_denied(set_data_dir):
    storage = set_data_dir / "data"
    written = _decision(
        "Write",
        {"file_path": "notes.txt", "content": PRIVATE_KEY},
        storage,
    )
    echoed = _decision("Bash", {"command": f'echo "{PRIVATE_KEY}"'}, storage)

    assert written is not None and written.action == "deny"
    assert written.gate_id == "deny-private-key-material"
    assert echoed is not None and echoed.action == "deny"


def test_env_files_keep_their_existing_rule(set_data_dir):
    decision = _decision(
        "Edit",
        {"file_path": ".env", "new_string": "TOKEN=1"},
        set_data_dir / "data",
    )

    assert decision is not None
    assert decision.gate_id == "ask-sensitive-env-edit"


@pytest.mark.parametrize(
    "tool,payload",
    [
        ("Write", {"file_path": "README.md", "content": "hello"}),
        ("Bash", {"command": "cat ~/.ssh/id_rsa.pub"}),
        ("Bash", {"command": "ls ~/.ssh"}),
        ("Bash", {"command": "git status"}),
        ("Edit", {"file_path": "src/app.py", "old_string": "a", "new_string": "b"}),
    ],
)
def test_ordinary_files_are_not_credential_prompts(set_data_dir, tool, payload):
    assert _decision(tool, payload, set_data_dir / "data") is None
