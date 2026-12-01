"""The reported version is the pyproject release, including the source fallback."""

import importlib
import json
import re
from pathlib import Path

import smartassist

ROOT = Path(__file__).resolve().parents[1]


def _pyproject_version() -> str:
    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return data["project"]["version"]


def _semver(version: str) -> str:
    match = re.fullmatch(r"(\d+\.\d+\.\d+)b(\d+)", version)
    assert match, version
    return f"{match.group(1)}-beta.{match.group(2)}"


def test_installed_version_matches_pyproject():
    assert smartassist.__version__ == _pyproject_version()


def test_source_fallback_matches_pyproject_when_metadata_is_missing(monkeypatch):
    import importlib.metadata as metadata

    def missing(_name):
        raise metadata.PackageNotFoundError

    monkeypatch.setattr(metadata, "version", missing)
    reloaded = importlib.reload(smartassist)

    assert reloaded.__version__ == _pyproject_version()


def test_npm_wrapper_and_plugin_use_the_same_release():
    semver = _semver(_pyproject_version())
    npm = json.loads((ROOT / "npm-package" / "package.json").read_text())
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())

    assert npm["version"] == semver
    assert plugin["version"] == semver
