"""Git command service used by the repository layer.

``GitClient`` wraps the handful of git invocations babyreqs needs so callers do
not have to thread ``repo_path`` through every function.  The module-level
``babyreqs_core.repository`` helpers delegate here to keep their historical API.
"""

from __future__ import annotations

import os
import subprocess

from .common import CommitResult


class GitClient:
    """A thin, injectable wrapper around the ``git`` executable."""

    def __init__(self, repo_path: str, runner=subprocess.run, executable: str = "git"):
        self.repo_path = os.path.abspath(repo_path)
        self._runner = runner
        self.executable = executable

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self._runner(
            [self.executable, "-C", self.repo_path, *args],
            text=True,
            capture_output=True,
            check=False,
        )

    @staticmethod
    def error(result: subprocess.CompletedProcess[str]) -> str:
        return (result.stderr or result.stdout or "git command failed").strip()

    def is_repository(self) -> bool:
        return (
            os.path.isdir(self.repo_path)
            and self.run("rev-parse", "--git-dir").returncode == 0
        )

    def stageable_paths(self, paths: list[str]) -> list[str]:
        """Keep paths that exist, are tracked, or were tracked at HEAD."""

        result: list[str] = []
        for path in sorted({name for name in paths if name}):
            if os.path.exists(os.path.join(self.repo_path, path)):
                result.append(path)
                continue
            tracked = self.run("ls-files", "--error-unmatch", "--", path)
            if tracked.returncode == 0:
                result.append(path)
                continue
            in_head = self.run("cat-file", "-e", f"HEAD:{path}")
            if in_head.returncode == 0:
                result.append(path)
        return result

    def stage_paths(self, paths: list[str]) -> str:
        """Stage only ``paths``; return an error message or an empty string."""

        existing = [
            path for path in paths if os.path.exists(os.path.join(self.repo_path, path))
        ]
        deleted = [path for path in paths if path not in existing]
        if existing:
            added = self.run("add", "-A", "--", *existing)
            if added.returncode != 0:
                return self.error(added)
        if deleted:
            removed = self.run("add", "-u", "--", *deleted)
            if removed.returncode != 0:
                return self.error(removed)
        return ""

    def commit(self, paths: list[str], message: str) -> CommitResult:
        """Stage and commit only ``paths``, leaving other changes alone."""

        paths = self.stageable_paths(paths)
        if not paths:
            return CommitResult(True, "Nothing to commit", False)

        error = self.stage_paths(paths)
        if error:
            return CommitResult(False, error)

        quiet = self.run("diff", "--cached", "--quiet", "--", *paths)
        if quiet.returncode == 0:
            return CommitResult(True, "No changes to commit", False)
        if quiet.returncode != 1:
            return CommitResult(False, self.error(quiet))

        return self.commit_staged(paths, message)

    def commit_staged(self, paths: list[str], message: str) -> CommitResult:
        """Commit paths that are already staged, without re-staging anything."""

        paths = self.stageable_paths(paths)
        if not paths:
            return CommitResult(True, "No changes to commit", False)
        committed = self.run("commit", "-m", message, "--", *paths)
        if committed.returncode != 0:
            return CommitResult(False, self.error(committed))
        head = self.run("rev-parse", "--short", "HEAD")
        return CommitResult(
            True, "", True, head.stdout.strip() if head.returncode == 0 else ""
        )

    def diff_cached(self, paths: list[str]) -> tuple[bool, str, str]:
        """Return ``(changed, diff_text, error_message)`` for staged paths."""

        quiet = self.run("diff", "--cached", "--quiet", "--", *paths)
        if quiet.returncode == 0:
            return False, "", ""
        if quiet.returncode != 1:
            return False, "", self.error(quiet)
        diff = self.run("diff", "--cached", "--", *paths)
        return True, diff.stdout if diff.returncode == 0 else "", ""

    def reset_paths(self, paths: list[str]) -> None:
        if paths:
            self.run("reset", "-q", "--", *paths)

    def diff_requirements(self) -> str:
        result = self.run("diff", "HEAD", "--", "REQ-*.yaml", "REQ_*.yaml")
        return result.stdout if result.returncode == 0 else ""
