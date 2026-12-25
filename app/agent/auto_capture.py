"""Local test-command execution for capturing failure or healthy test runs."""

from __future__ import annotations

import shlex
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.errors import TestCommandError
from app.ingestion.github_repos import parse_github_url
from app.schemas import (
    CommandRunStatus,
    DiagnosisRequest,
    DiagnosisResponse,
    DiagnosisStatus,
    FailureCategory,
    ParsedLog,
    TestCommandResult,
)

_MAX_CAPTURED_OUTPUT_CHARS = 20_000
_MAX_OUTPUT_SUMMARY_CHARS = 600


@dataclass(frozen=True, slots=True)
class CapturedFailure:
    """Output captured from a test command run."""

    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float

    @property
    def passed(self) -> bool:
        return self.exit_code == 0

    @property
    def log(self) -> str:
        if self.stdout.strip():
            return self.stdout
        if self.stderr.strip():
            return self.stderr
        if self.passed:
            return "test_command succeeded with exit code 0\n"
        return f"test_command failed with exit code {self.exit_code}\n"


def apply_captured_failure(
    request: DiagnosisRequest,
    captured: CapturedFailure,
) -> DiagnosisRequest:
    """Return a copy of a diagnosis request populated with captured failure output."""
    captured_log = captured.log
    updates: dict[str, Any] = {
        "raw_log": captured_log,
        "log": captured_log,
        "stderr": captured.stderr if captured.stderr.strip() else None,
    }
    return request.model_copy(update=updates)


def _clip_output(value: str, limit: int = _MAX_CAPTURED_OUTPUT_CHARS) -> str:
    return value[:limit]


def _output_summary(captured: CapturedFailure) -> str:
    combined = captured.stdout.strip() or captured.stderr.strip()
    if combined:
        lines = [line.strip() for line in combined.splitlines() if line.strip()]
        selected = lines[-1:] if captured.passed else lines[:3]
        summary = " | ".join(selected)
    elif captured.passed:
        summary = "Command exited with code 0 (no output)."
    else:
        summary = captured.log.strip() or f"Command exited with code {captured.exit_code}."
    if len(summary) > _MAX_OUTPUT_SUMMARY_CHARS:
        summary = summary[: _MAX_OUTPUT_SUMMARY_CHARS - 3].rstrip() + "..."
    return summary


def build_command_result(captured: CapturedFailure) -> TestCommandResult:
    """Convert captured command output into a structured, bounded result."""
    return TestCommandResult(
        status=CommandRunStatus.PASSED if captured.passed else CommandRunStatus.FAILED,
        command=captured.command,
        exit_code=captured.exit_code,
        duration_seconds=max(0.0, captured.duration_seconds),
        output_summary=_output_summary(captured),
        stdout=_clip_output(captured.stdout),
        stderr=_clip_output(captured.stderr),
    )


def repository_display_name(request: DiagnosisRequest, resolved_repo: Path) -> str:
    """Return a concise repository label for API responses and healthy results."""
    if request.github_url:
        try:
            return parse_github_url(request.github_url).slug
        except ValueError:
            pass
    if request.repository:
        return request.repository
    return resolved_repo.name or str(resolved_repo)


def build_healthy_response(
    captured: CapturedFailure,
    *,
    request_id: str,
    repository: str,
) -> DiagnosisResponse:
    """Build a successful diagnosis response for a zero-exit test command."""
    command_result = build_command_result(captured)
    summary = "All checks passed — no errors found."
    report_markdown = (
        "## TracePilot Health Check\n\n"
        "**Status:** Passed — all checks passed and no errors were found.\n\n"
        f"- **Repository:** {repository}\n"
        f"- **Command:** `{captured.command}`\n"
        "- **Exit code:** 0\n"
        f"- **Duration:** {captured.duration_seconds:.2f}s\n\n"
        "### Output summary\n\n"
        f"{command_result.output_summary}\n"
    )
    return DiagnosisResponse(
        request_id=request_id,
        status=DiagnosisStatus.HEALTHY,
        healthy=True,
        repository=repository,
        command_result=command_result,
        category=FailureCategory.UNKNOWN,
        category_confidence=1.0,
        root_cause_confidence=1.0,
        summary=summary,
        root_cause="No failure detected: the test command exited successfully with code 0.",
        explanation=(
            "TracePilot ran the repository's test command and it completed without errors. "
            "No log parsing, retrieval, or patch generation was needed."
        ),
        report_markdown=report_markdown,
        parsed_log=ParsedLog(
            raw_chars=len(captured.stdout),
            sanitized_chars=len(captured.stdout),
            exit_code=0,
        ),
        latency_ms=max(0.0, round(captured.duration_seconds * 1_000, 2)),
    )


def _validate_test_command(command: str) -> list[str]:
    cleaned = command.strip()
    if not cleaned:
        raise TestCommandError("test_command must be a non-empty single-line shell command")
    if "\x00" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise TestCommandError("test_command must be a single-line shell command")
    try:
        args = shlex.split(cleaned, posix=True)
    except ValueError as exc:
        raise TestCommandError(f"test_command could not be parsed: {exc}") from exc
    if not args:
        raise TestCommandError("test_command must include an executable")
    return args


class TestCommandRunner:
    """Run a test command without a shell, with a timeout and captured output."""

    def __init__(
        self,
        settings: Settings,
        *,
        runner: Callable[..., Any] | None = None,
    ) -> None:
        self.settings = settings
        self._runner = runner

    def run(self, repo_path: str | Path, command: str) -> CapturedFailure:
        """Execute a test command in ``repo_path`` and capture its output.

        Both zero and non-zero exit codes are returned so callers can surface a
        healthy result or diagnose a captured failure. Shell expansion is never used.
        """
        args = _validate_test_command(command)
        resolved = self.settings.resolve_repo_path(repo_path)
        timeout = self.settings.test_command_timeout_seconds
        started = time.perf_counter()
        kwargs: dict[str, Any] = {
            "cwd": str(resolved),
            "stdin": subprocess.DEVNULL,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "check": False,
            "shell": False,
        }
        try:
            if self._runner is None:
                completed = subprocess.run(args, **kwargs)
            else:
                completed = self._runner(args, **kwargs)
        except FileNotFoundError as exc:
            raise TestCommandError(
                f"Could not start test_command: executable not found: {args[0]}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TestCommandError(
                f"test_command timed out after {timeout:g} seconds"
            ) from exc
        except OSError as exc:
            raise TestCommandError(f"Could not run test_command: {exc}") from exc

        duration = time.perf_counter() - started
        stdout = (completed.stdout or "").replace("\x00", "")
        stderr = (completed.stderr or "").replace("\x00", "")
        return CapturedFailure(
            command=command.strip(),
            exit_code=int(completed.returncode),
            stdout=stdout,
            stderr=stderr,
            duration_seconds=duration,
        )
