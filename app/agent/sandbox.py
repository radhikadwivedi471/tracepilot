"""Optional Docker-isolated verification of generated patches."""

from __future__ import annotations

import io
import logging
import os
import re
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

from app.config import Settings
from app.errors import SandboxError
from app.schemas import SandboxResult, SandboxStatus

logger = logging.getLogger(__name__)

WORKSPACE_PATH = "/workspace"
PATCH_FILENAME = ".tracepilot-verification.patch"
KEEPALIVE_COMMAND = ["sh", "-c", "while :; do sleep 3600; done"]
_TRUNCATION_MARKER = "\n... [output truncated] ...\n"
_SANDBOX_USER_RE = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(?::[A-Za-z0-9_][A-Za-z0-9_.-]*)?$"
)

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_FILES = 10_000

_EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".idea",
        ".vscode",
        "htmlcov",
    }
)
_EXCLUDED_RELATIVE_PREFIXES = ("data/chroma",)
_EXCLUDED_FILE_NAMES = frozenset({".coverage", ".DS_Store"})


def _add_directory(tar: tarfile.TarFile, arcname: str) -> None:
    info = tarfile.TarInfo(arcname)
    info.type = tarfile.DIRTYPE
    info.mode = 0o755
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    tar.addfile(info)


def _add_file(tar: tarfile.TarFile, arcname: str, data: bytes, *, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(arcname)
    info.size = len(data)
    info.mode = mode
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    tar.addfile(info, io.BytesIO(data))


def _is_excluded_relative_path(relative: Path) -> bool:
    posix = relative.as_posix()
    return any(
        posix == prefix or posix.startswith(prefix + "/")
        for prefix in _EXCLUDED_RELATIVE_PREFIXES
    )


def build_workspace_archive(repo_path: Path, patch: str) -> bytes:
    """Create a bounded tar archive containing a repo copy and the patch file."""
    buffer = io.BytesIO()
    file_count = 0
    total_file_bytes = 0

    def _walk_error(error: OSError) -> None:
        raise SandboxError(
            f"Unable to read repository for sandbox verification: {error}"
        ) from error

    with tarfile.open(fileobj=buffer, mode="w") as tar:
        _add_directory(tar, "workspace")
        for current_root, dirnames, filenames in os.walk(
            repo_path, topdown=True, followlinks=False, onerror=_walk_error
        ):
            root = Path(current_root)
            relative_root = root.relative_to(repo_path)
            kept_directories: list[tuple[str, Path]] = []
            for name in sorted(dirnames):
                relative = relative_root / name
                full_path = root / name
                if (
                    name in _EXCLUDED_DIR_NAMES
                    or _is_excluded_relative_path(relative)
                    or full_path.is_symlink()
                ):
                    continue
                kept_directories.append((name, relative))
                _add_directory(tar, f"workspace/{relative.as_posix()}")
            dirnames[:] = [name for name, _ in kept_directories]

            for name in sorted(filenames):
                relative = relative_root / name
                full_path = root / name
                if (
                    relative.as_posix() == PATCH_FILENAME
                    or name in _EXCLUDED_FILE_NAMES
                    or name.endswith((".pyc", ".pyo"))
                    or _is_excluded_relative_path(relative)
                    or full_path.is_symlink()
                    or not full_path.is_file()
                ):
                    continue
                try:
                    stat = full_path.stat()
                    if stat.st_size > MAX_SINGLE_FILE_BYTES:
                        raise SandboxError(
                            f"Repository file is too large for sandbox verification: {relative}"
                        )
                    file_count += 1
                    if file_count > MAX_ARCHIVE_FILES:
                        raise SandboxError(
                            "Repository has too many files for sandbox verification "
                            f"(limit {MAX_ARCHIVE_FILES})"
                        )
                    total_file_bytes += stat.st_size
                    if total_file_bytes > MAX_ARCHIVE_BYTES:
                        raise SandboxError(
                            "Repository is too large for sandbox verification "
                            f"(limit {MAX_ARCHIVE_BYTES} bytes)"
                        )
                    data = full_path.read_bytes()
                except OSError as exc:
                    raise SandboxError(
                        f"Unable to read repository file {relative}: {exc}"
                    ) from exc
                mode = 0o755 if stat.st_mode & 0o111 else 0o644
                _add_file(tar, f"workspace/{relative.as_posix()}", data, mode=mode)

        patch_bytes = patch.encode("utf-8")
        if total_file_bytes + len(patch_bytes) > MAX_ARCHIVE_BYTES:
            raise SandboxError(
                "Repository and patch are too large for sandbox verification "
                f"(limit {MAX_ARCHIVE_BYTES} bytes)"
            )
        _add_file(tar, f"workspace/{PATCH_FILENAME}", patch_bytes)

    return buffer.getvalue()


def _exec_exit_code(exec_result: Any) -> int:
    if isinstance(exec_result, tuple) and len(exec_result) == 2:
        exit_code = exec_result[0]
    else:
        exit_code = getattr(exec_result, "exit_code", None)
    if exit_code is None:
        return -1
    try:
        return int(exit_code)
    except (TypeError, ValueError):
        return -1


def _exec_output(exec_result: Any) -> Any:
    if isinstance(exec_result, tuple) and len(exec_result) == 2:
        return exec_result[1]
    return getattr(exec_result, "output", None)


def _decode_output(output: Any, limit: int) -> str:
    if output is None:
        return ""
    if isinstance(output, tuple):
        output = b"".join(part for part in output if isinstance(part, bytes))
    if isinstance(output, bytes):
        text = output.decode("utf-8", errors="replace")
    elif isinstance(output, str):
        text = output
    else:
        text = str(output)
    text = text.replace("\x00", "")
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = _TRUNCATION_MARKER
    if len(marker) >= limit:
        return text[-limit:]
    return marker + text[-(limit - len(marker)) :]


class DockerSandboxVerifier:
    """Apply an LLM patch and run a verification command in a locked-down container."""

    def __init__(self, settings: Settings, *, client: Any | None = None) -> None:
        self.settings = settings
        self._client = client
        self._client_lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        with self._client_lock:
            if self._client is None:
                try:
                    import docker
                except Exception as exc:
                    raise SandboxError(
                        f"Docker SDK is not available: {type(exc).__name__}"
                    ) from exc
                try:
                    self._client = docker.from_env()
                except Exception as exc:
                    raise SandboxError(
                        "Unable to initialize Docker client: "
                        f"{type(exc).__name__}: {str(exc)[:300]}"
                    ) from exc
        return self._client

    def verify(self, *, repo_path: Path, patch: str, command: str) -> SandboxResult:
        """Verify a patch in an isolated container and return a structured result."""
        started = time.perf_counter()
        if not self.settings.sandbox_enabled:
            raise SandboxError("Docker sandbox verification is disabled")
        if not isinstance(patch, str) or not patch.strip():
            raise SandboxError("Sandbox verification requires a non-empty patch")
        if not isinstance(command, str) or not command.strip():
            raise SandboxError("Sandbox verification requires a non-empty command")
        if any(character in command for character in ("\x00", "\n", "\r")):
            raise SandboxError("Sandbox verification command must be a single line")
        command = command.strip()

        user = self.settings.sandbox_user.strip()
        if not _SANDBOX_USER_RE.fullmatch(user):
            raise SandboxError(
                "TRACEPILOT_SANDBOX_USER must be a valid user or user:group name"
            )

        repo = Path(repo_path)
        try:
            resolved_repo = repo.resolve(strict=True)
        except OSError as exc:
            raise SandboxError(f"Repository path is not accessible: {repo}") from exc
        if not resolved_repo.is_dir():
            raise SandboxError("Repository path must be a directory")

        patch_text = patch if patch.endswith("\n") else patch + "\n"
        archive = build_workspace_archive(resolved_repo, patch_text)
        client = self._get_client()

        container: Any | None = None
        try:
            try:
                container = client.containers.create(
                    image=self.settings.sandbox_image,
                    command=list(KEEPALIVE_COMMAND),
                    working_dir=WORKSPACE_PATH,
                    user="0:0",
                    network_disabled=bool(self.settings.sandbox_network_disabled),
                    mem_limit=self.settings.sandbox_memory_limit,
                    pids_limit=self.settings.sandbox_pids_limit,
                    nano_cpus=self.settings.sandbox_nano_cpus,
                    cap_drop=["ALL"],
                    cap_add=["CHOWN"],
                    security_opt=["no-new-privileges:true"],
                    init=True,
                    labels={"tracepilot.sandbox": "verification"},
                )
            except Exception as exc:
                raise SandboxError(
                    "Unable to create sandbox container "
                    f"(image {self.settings.sandbox_image!r}): "
                    f"{type(exc).__name__}: {str(exc)[:400]}"
                ) from exc

            container.start()
            container.put_archive("/", archive)

            chown_result = container.exec_run(
                ["chown", "-R", user, WORKSPACE_PATH],
                user="0:0",
                demux=False,
            )
            if _exec_exit_code(chown_result) != 0:
                detail = _decode_output(
                    _exec_output(chown_result),
                    self.settings.sandbox_max_output_chars,
                ).strip()[:500]
                raise SandboxError(
                    f"Unable to prepare sandbox workspace permissions: {detail or 'chown failed'}"
                )

            apply_result = container.exec_run(
                ["git", "apply", "--whitespace=nowarn", PATCH_FILENAME],
                workdir=WORKSPACE_PATH,
                user=user,
                demux=False,
            )
            apply_exit = _exec_exit_code(apply_result)
            apply_output = _decode_output(
                _exec_output(apply_result),
                self.settings.sandbox_max_output_chars,
            )
            if apply_exit != 0:
                detail = apply_output.strip()[-500:] or f"git apply exited with code {apply_exit}"
                return SandboxResult(
                    status=SandboxStatus.FAILED,
                    ran=False,
                    patch_applied=False,
                    exit_code=None,
                    container_exit_code=None,
                    timed_out=False,
                    duration_seconds=round(time.perf_counter() - started, 2),
                    reason=f"Patch did not apply cleanly: {detail}",
                    command=command,
                    image=self.settings.sandbox_image,
                    stdout=apply_output,
                    stderr="",
                )

            timeout_seconds = int(self.settings.sandbox_timeout_seconds)
            verify_result = container.exec_run(
                [
                    "timeout",
                    "-k",
                    "5s",
                    f"{timeout_seconds}s",
                    "sh",
                    "-c",
                    command,
                ],
                workdir=WORKSPACE_PATH,
                user=user,
                demux=False,
            )
            exit_code = _exec_exit_code(verify_result)
            output = _decode_output(
                _exec_output(verify_result),
                self.settings.sandbox_max_output_chars,
            )
            timed_out = exit_code in {124, 137}
            status = SandboxStatus.PASSED if exit_code == 0 else SandboxStatus.FAILED
            reason: str | None = None
            if timed_out:
                reason = f"Verification command timed out after {timeout_seconds} seconds."
            elif exit_code != 0:
                reason = f"Verification command exited with code {exit_code}."
            return SandboxResult(
                status=status,
                ran=True,
                patch_applied=True,
                exit_code=exit_code,
                container_exit_code=None,
                timed_out=timed_out,
                duration_seconds=round(time.perf_counter() - started, 2),
                reason=reason,
                command=command,
                image=self.settings.sandbox_image,
                stdout=output,
                stderr="",
            )
        except SandboxError:
            raise
        except Exception as exc:
            raise SandboxError(
                f"Docker sandbox verification failed: {type(exc).__name__}: {str(exc)[:500]}"
            ) from exc
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception as exc:
                    logger.warning(
                        "Failed to remove sandbox container: %s: %s",
                        type(exc).__name__,
                        str(exc)[:200],
                    )
