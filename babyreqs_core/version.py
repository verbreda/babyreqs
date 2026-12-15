"""Application name and version information for babyreqs.

``VERSION`` is the single source of truth at runtime and is kept in sync with
``project.version`` in ``pyproject.toml`` during release.  Installed package
metadata is deliberately not consulted: a source checkout can contain a stale
``*.egg-info`` directory, which would make the About dialog report an old
version even though the code being run is newer.
"""

from __future__ import annotations

APP_NAME = "babyreqs"
DESCRIPTION = (
    "Git-backed YAML requirements editor with Markdown, math and PlantUML support"
)

# Keep in sync with ``project.version`` in pyproject.toml.
VERSION = "0.3.3"
__version__ = VERSION

__all__ = ["APP_NAME", "DESCRIPTION", "VERSION", "__version__"]
