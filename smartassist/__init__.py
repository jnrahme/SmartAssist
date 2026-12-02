"""SmartAssist — local project memory for coding agents."""

from importlib.metadata import version, PackageNotFoundError

try:
    __version__ = version("smartassist")
except PackageNotFoundError:
    __version__ = "1.1.0b1"
