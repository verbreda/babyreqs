"""Exception hierarchy for pyreqs.

The concrete classes also inherit from the standard exceptions that the older
functional API raised (``ValueError``/``RuntimeError``) so existing callers can
keep catching the broad built-in types while new code can catch the specific
pyreqs error.
"""

from __future__ import annotations


class PyreqsError(Exception):
    """Base class for all pyreqs-specific failures."""


class ValidationError(PyreqsError, ValueError):
    """A requirement value or repository change failed validation."""


class RepositoryError(PyreqsError, RuntimeError):
    """A repository operation could not be completed."""


class CommitError(RepositoryError):
    """A git commit failed or was rejected."""
