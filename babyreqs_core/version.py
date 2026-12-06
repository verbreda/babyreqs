"""Application name and version information for babyreqs.

The version is read from the installed package metadata when available so a
release only has to be bumped in ``pyproject.toml``.  Frozen PyInstaller builds
and source checkouts may not have metadata, so a fallback keeps the About dialog
useful there as well.
"""

from __future__ import annotations

from importlib import metadata

APP_NAME = "babyreqs"
DESCRIPTION = (
    "Git-backed YAML requirements editor with Markdown, math and PlantUML support"
)

# Keep in sync with ``project.version`` in pyproject.toml.
_FALLBACK_VERSION = "0.2.1"


def _detect_version() -> str:
    try:
        return metadata.version(APP_NAME)
    except metadata.PackageNotFoundError:
        return _FALLBACK_VERSION
    except Exception:  # pragma: no cover - defensive for unusual environments
        return _FALLBACK_VERSION


VERSION = _detect_version()
__version__ = VERSION

__all__ = ["APP_NAME", "DESCRIPTION", "VERSION", "__version__"]
