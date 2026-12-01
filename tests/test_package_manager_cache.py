"""Package-manager detection must notice lockfile and package.json changes."""

import json

from smartassist.project_facts import _commit_convention, detect_package_manager, stale_reason


def test_a_lockfile_added_after_the_first_read_is_visible(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    assert detect_package_manager(str(tmp_path)) is None

    (tmp_path / "yarn.lock").write_text("")

    assert detect_package_manager(str(tmp_path)) == "yarn"
    assert stale_reason("Run npm test", tmp_path) == "uses npm but this project uses yarn"


def test_package_manager_field_edit_replaces_the_cached_lockfile(tmp_path):
    package = tmp_path / "package.json"
    package.write_text("{}")
    (tmp_path / "yarn.lock").write_text("")
    assert detect_package_manager(str(tmp_path)) == "yarn"

    package.write_text(json.dumps({"packageManager": "pnpm@9.0.0"}))

    assert detect_package_manager(str(tmp_path)) == "pnpm"


def test_commitlint_added_after_the_first_read_is_visible(tmp_path):
    assert _commit_convention(str(tmp_path)) is None

    (tmp_path / "commitlint.config.js").write_text("")

    assert _commit_convention(str(tmp_path)) == "conventional"
    assert stale_reason("Use format: [TICKET-XXX] Description", tmp_path)
