"""Exception hierarchy for babyreqs.

The concrete classes also inherit from the standard exceptions that the older
functional API raised (``ValueError``/``RuntimeError``) so existing callers can
keep catching the broad built-in types while new code can catch the specific
babyreqs error.
"""

from __future__ import annotations


class BabyreqsError(Exception):
    """Base class for all babyreqs-specific failures."""


class ValidationError(BabyreqsError, ValueError):
    """A requirement value or repository change failed validation."""


class RepositoryError(BabyreqsError, RuntimeError):
    """A repository operation could not be completed."""


class CommitError(RepositoryError):
    """A git commit failed or was rejected."""
