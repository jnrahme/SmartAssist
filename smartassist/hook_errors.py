"""Record hook failures that used to disappear into ``except Exception: pass``.

The hooks must keep running when a side effect fails. They also have to leave
a trace, or the learning loop can stop and nobody can see why.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path


def hook_error_log(storage: Path) -> Path:
    return Path(storage) / "hook_errors.log"


def record_hook_error(hook: str, where: str, exc: BaseException) -> None:
    """Append one line to the project hook-error log. Never raises."""
    message = f"{type(exc).__name__}: {exc}"
    line = f"{time.time():.0f} {hook} {where}: {message[:300]}\n"
    try:
        from smartassist.config import get_storage_path

        path = hook_error_log(get_storage_path())
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except Exception:
        print(f"SmartAssist {hook} {where}: {type(exc).__name__}", file=sys.stderr)


def recent_hook_errors(storage: Path, limit: int = 3) -> list[str]:
    path = hook_error_log(storage)
    if not path.exists():
        return []
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []
    return lines[-limit:]
