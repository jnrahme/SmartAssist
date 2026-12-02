"""The npm wrapper must forward CLI arguments without a shell."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
CLI = ROOT / "npm-package" / "bin" / "cli.js"


def _node():
    return shutil.which("node")


@pytest.fixture
def node():
    binary = _node()
    if binary is None:
        pytest.skip("node is not installed")
    return binary


def _fake_smartassist(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "smartassist"
    path.write_text(body)
    path.chmod(0o755)
    return path


def test_wrapper_does_not_shell_split_arguments_or_metacharacters(tmp_path, node):
    marker = tmp_path / "side-effect"
    argv_out = tmp_path / "argv.txt"
    _fake_smartassist(
        tmp_path,
        "\n".join(
            [
                "#!/bin/sh",
                'out="$SMARTASSIST_ARGV_OUT"',
                ': > "$out"',
                'for arg in "$@"; do',
                '  printf "%s\\n" "$arg" >> "$out"',
                "done",
                "exit 0",
                "",
            ]
        ),
    )
    payload = f"say hello world; touch {marker}"
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}{os.pathsep}{env.get('PATH', '')}"
    env["SMARTASSIST_ARGV_OUT"] = str(argv_out)

    proc = subprocess.run(
        [node, str(CLI), "ask", payload],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert not marker.exists()
    assert argv_out.read_text().splitlines() == ["ask", payload]


def test_wrapper_preserves_nonzero_exit_code(tmp_path, node):
    _fake_smartassist(tmp_path, "#!/bin/sh\nexit 3\n")
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}{os.pathsep}{env.get('PATH', '')}"

    proc = subprocess.run(
        [node, str(CLI), "doctor"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 3


def test_windows_forwarding_quotes_each_argument(tmp_path, node):
    proc = subprocess.run(
        [
            node,
            "-e",
            "const cli = require(process.argv[1]);"
            "process.stdout.write(JSON.stringify(cli.forwardSpec("
            "['hello world', 'a&b;c', '%TEMP%'], 'win32')));",
            str(CLI),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    spec = json.loads(proc.stdout)
    assert spec["options"]["shell"] is False
    command_line = spec["args"][-1]
    assert "hello world" in command_line
    assert '"hello world"' in command_line or "'hello world'" in command_line
    assert "a&b;c" in command_line
    assert "&" not in command_line.replace('"a&b;c"', "").replace("'a&b;c'", "")
    assert "%%TEMP%%" in command_line
