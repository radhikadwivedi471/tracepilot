"""Safe public GitHub URL validation and managed shallow cloning."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.config import Settings
from app.errors import RepositoryCloneError

_GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_GITHUB_REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_GIT_CLONE_TIMEOUT_MESSAGE = "GitHub repository clone timed out after {timeout:g} seconds"


@dataclass(frozen=True, slots=True)
class GitHubRepo:
    """A validated public GitHub repository coordinate."""

    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"

    @property
    def directory_name(self) -> str:
        return f"{self.owner}--{self.name}".lower()


def parse_github_url(value: str) -> GitHubRepo:
    """Validate and parse a canonical public GitHub repository URL.

    Only HTTPS GitHub repository root URLs are accepted. Credentials, ports,
    query strings, fragments, percent-encoding, extra path segments, and
    traversal-like owner/repository names are rejected.
    """
    if not isinstance(value, str):
        raise ValueError("github_url must be a string")
    raw = value.strip()
    if not raw:
        raise ValueError("github_url must not be empty")
    if len(raw) > 2048:
        raise ValueError("github_url must be at most 2048 characters")
    if _CONTROL_RE.search(raw):
        raise ValueError("github_url contains invalid control characters")

    try:
        parsed = urlsplit(raw)
    except ValueError as exc:
        raise ValueError("github_url is not a valid URL") from exc

    if parsed.scheme.lower() != "https":
        raise ValueError("github_url must use https://github.com/owner/repo")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("github_url must not contain credentials")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("github_url contains an invalid port") from exc
    if port is not None:
        raise ValueError("github_url must not include a port")
    if parsed.query or parsed.fragment or "?" in raw or "#" in raw:
        raise ValueError("github_url must not include a query string or fragment")
    if "%" in parsed.path or "\\" in parsed.path:
        raise ValueError("github_url contains an unsupported encoded path")

    host = (parsed.hostname or "").lower()
    if host not in _GITHUB_HOSTS:
        raise ValueError("github_url must point to github.com")

    path = parsed.path[:-1] if parsed.path.endswith("/") else parsed.path
    segments = path.split("/")
    if len(segments) != 3 or segments[0] != "" or not segments[1] or not segments[2]:
        raise ValueError("github_url must have the form https://github.com/owner/repo")
    owner, name = segments[1], segments[2]
    if name.lower().endswith(".git"):
        name = name[:-4]
    if not owner or not name or len(owner) > 100 or len(name) > 100:
        raise ValueError("github_url has an invalid owner or repository name")
    for segment in (owner, name):
        if segment in {".", ".."} or segment.endswith(".") or not _SEGMENT_RE.fullmatch(segment):
            raise ValueError("github_url has an invalid owner or repository name")

    return GitHubRepo(owner=owner, name=name)


def normalize_github_url(value: str) -> str:
    """Return the canonical HTTPS clone URL for a public GitHub repository."""
    return parse_github_url(value).clone_url


def validate_github_ref(value: str) -> str:
    """Validate an optional branch, tag, or ref name for shallow cloning."""
    if not isinstance(value, str):
        raise ValueError("github_ref must be a string")
    if not value:
        raise ValueError("github_ref must not be empty")
    if len(value) > 120:
        raise ValueError("github_ref must be at most 120 characters")
    if not _GITHUB_REF_RE.fullmatch(value):
        raise ValueError("github_ref contains invalid characters")
    if value.startswith("-"):
        raise ValueError("github_ref must not start with '-'")
    if ".." in value:
        raise ValueError("github_ref must not contain '..'")
    return value


class GitHubRepoCloner:
    """Shallow-clone public GitHub repositories into the managed clone directory."""

    def __init__(
        self,
        settings: Settings,
        *,
        runner: Callable[..., Any] | None = None,
    ) -> None:
        self.settings = settings
        self._runner = runner
        self._lock = threading.RLock()

    @property
    def clone_root(self) -> Path:
        return self.settings.resolved_cloned_repos_dir()

    def clone(self, github_url: str, github_ref: str | None = None) -> Path:
        """Validate the URL and ref, shallow-clone, and return the managed local path."""
        try:
            repo = parse_github_url(github_url)
            ref = validate_github_ref(github_ref) if github_ref is not None else None
        except ValueError as exc:
            raise RepositoryCloneError(str(exc)) from exc

        with self._lock:
            root = self.clone_root
            try:
                root.mkdir(parents=True, exist_ok=True)
                resolved_root = root.resolve(strict=True)
            except OSError as exc:
                raise RepositoryCloneError(
                    f"Could not create the managed clone directory: {exc}"
                ) from exc
            if not resolved_root.is_dir():
                raise RepositoryCloneError("Managed clone path must be a directory")

            destination = resolved_root / repo.directory_name
            if destination.parent != resolved_root:
                raise RepositoryCloneError("Clone destination escapes the managed clone directory")

            try:
                temp_base = Path(
                    tempfile.mkdtemp(prefix=f".{repo.directory_name}-", dir=resolved_root)
                )
            except OSError as exc:
                raise RepositoryCloneError(
                    f"Could not create a temporary clone directory: {exc}"
                ) from exc

            checkout = temp_base / "repo"
            backup: Path | None = None
            try:
                checkout.mkdir()
                self._run_clone(repo.clone_url, checkout, ref)
                resolved_checkout = checkout.resolve(strict=True)
                if not resolved_checkout.is_dir() or not resolved_checkout.is_relative_to(
                    resolved_root
                ):
                    raise RepositoryCloneError(
                        "Git clone did not create a safe checkout inside the managed directory"
                    )

                if destination.exists() or destination.is_symlink():
                    backup = resolved_root / f".{repo.directory_name}.old-{uuid.uuid4().hex}"
                    destination.rename(backup)
                try:
                    resolved_checkout.rename(destination)
                except OSError:
                    if backup is not None and not destination.exists() and backup.exists():
                        backup.rename(destination)
                        backup = None
                    raise
                return destination.resolve()
            except RepositoryCloneError:
                raise
            except OSError as exc:
                raise RepositoryCloneError(
                    f"Could not store the cloned repository: {exc}"
                ) from exc
            finally:
                shutil.rmtree(temp_base, ignore_errors=True)
                if backup is not None:
                    if backup.is_dir() and not backup.is_symlink():
                        shutil.rmtree(backup, ignore_errors=True)
                    else:
                        backup.unlink(missing_ok=True)

    def _run_clone(
        self, clone_url: str, checkout: Path, github_ref: str | None = None
    ) -> None:
        args = [
            "git",
            "clone",
            "--depth",
            "1",
            "--single-branch",
            "--no-tags",
        ]
        if github_ref is not None:
            args.extend(["--branch", github_ref])
        args.extend(
            [
                "--",
                clone_url,
                str(checkout),
            ]
        )
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        timeout = self.settings.github_clone_timeout_seconds
        kwargs: dict[str, Any] = {
            "env": env,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "check": False,
            "shell": False,
            "stdin": subprocess.DEVNULL,
        }
        try:
            if self._runner is None:
                completed = subprocess.run(args, **kwargs)
            else:
                completed = self._runner(args, **kwargs)
        except FileNotFoundError as exc:
            raise RepositoryCloneError(
                "Git is not installed or not available on PATH"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RepositoryCloneError(
                _GIT_CLONE_TIMEOUT_MESSAGE.format(timeout=timeout)
            ) from exc
        except OSError as exc:
            raise RepositoryCloneError(f"Could not start git clone: {exc}") from exc

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            if len(detail) > 500:
                detail = detail[-500:]
            message = f"git clone failed with exit code {completed.returncode}"
            if detail:
                message = f"{message}: {detail}"
            raise RepositoryCloneError(message)
