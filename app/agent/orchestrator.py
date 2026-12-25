"""Multi-step diagnosis orchestrator: triage, root cause, patch, verification, reporting."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.agent.auto_capture import (
    TestCommandRunner,
    apply_captured_failure,
    build_healthy_response,
    repository_display_name,
)
from app.agent.llm import LLMClient, LLMCompletion, OpenAICompatibleLLM, parse_json_object
from app.agent.prompts import (
    PATCH_SYSTEM_PROMPT,
    ROOT_CAUSE_SYSTEM_PROMPT,
    TRIAGE_SYSTEM_PROMPT,
    build_patch_user_prompt,
    build_retrieval_query,
    build_root_cause_user_prompt,
    build_triage_user_prompt,
)
from app.config import Settings
from app.errors import (
    ConfigurationError,
    GitHubReportingError,
    LLMResponseError,
    PatchValidationError,
    TestCommandError,
)
from app.ingestion.log_parser import LogParser
from app.ingestion.repo_indexer import repository_id
from app.integrations.github_reporter import GitHubReporter
from app.rag.retriever import HybridRetriever
from app.schemas import (
    DiagnosisRequest,
    DiagnosisResponse,
    PatchPlan,
    RetrievedChunk,
    RetrievedReference,
    RootCauseAnalysis,
    SandboxResult,
    SandboxStatus,
    TokenUsage,
    TriageResult,
)

logger = logging.getLogger(__name__)

MAX_STRUCTURED_ATTEMPTS = 2
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@(?: .*)?$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_ALLOWED_MODES = frozenset({"100644", "100755"})
_REJECTED_PATCH_MARKERS = (
    "GIT binary patch",
    "Binary files ",
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
    "similarity index ",
    "dissimilarity index ",
)

StageCallback = Callable[[str, str], Awaitable[None] | None]
STAGE_MESSAGES: dict[str, str] = {
    "cloning": "Cloning repo...",
    "indexing": "AST indexing...",
    "retrieving": "Hybrid RAG search...",
    "analyzing": "Synthesizing patch...",
    "verifying": "Validating patch & sandbox check...",
    "reporting": "Reporting results...",
}


def emit_stage(on_stage: StageCallback | None, stage: str) -> None:
    """Notify a progress callback, awaiting async callbacks when possible."""
    if on_stage is None:
        return
    outcome = on_stage(stage, STAGE_MESSAGES[stage])
    if not inspect.isawaitable(outcome):
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(outcome)
    else:
        asyncio.ensure_future(outcome)


class PatchVerifier(Protocol):
    """Verifier capable of applying a patch and running a command in isolation."""

    def verify(self, *, repo_path: Path, patch: str, command: str) -> SandboxResult:
        """Return a sandbox verification result."""


T = TypeVar("T", bound=BaseModel)


@dataclass(slots=True)
class _CallOutcome(Generic[T]):
    value: T
    usage: TokenUsage
    model: str


def add_usage(total: TokenUsage, addition: TokenUsage) -> TokenUsage:
    calls = addition.calls
    if calls == 0 and (addition.prompt_tokens or addition.completion_tokens):
        calls = 1
    total_tokens = addition.total_tokens
    if total_tokens == 0:
        total_tokens = addition.prompt_tokens + addition.completion_tokens
    return TokenUsage(
        prompt_tokens=total.prompt_tokens + max(0, addition.prompt_tokens),
        completion_tokens=total.completion_tokens + max(0, addition.completion_tokens),
        total_tokens=total.total_tokens + max(0, total_tokens),
        calls=total.calls + calls,
    )


def _strip_outer_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _normalize_affected_file_symbols(payload: dict[str, Any]) -> dict[str, Any]:
    affected_files = payload.get("affected_files")
    if not isinstance(affected_files, list):
        return payload
    changed = False
    normalized_files: list[Any] = []
    for entry in affected_files:
        if isinstance(entry, dict) and isinstance(entry.get("symbols"), str):
            raw_symbols = entry["symbols"].strip()
            normalized_files.append(
                {**entry, "symbols": [raw_symbols] if raw_symbols else []}
            )
            changed = True
        else:
            normalized_files.append(entry)
    if not changed:
        return payload
    return {**payload, "affected_files": normalized_files}


def _validate_repo_relative_path(path: str) -> str:
    if not path:
        raise PatchValidationError("Patch contains an empty file path")
    if "\x00" in path or "\n" in path or "\r" in path:
        raise PatchValidationError("Patch path contains an invalid control character")
    if "\\" in path:
        raise PatchValidationError("Patch paths must use forward slashes")
    if path.startswith("/") or _WINDOWS_DRIVE_RE.match(path):
        raise PatchValidationError(f"Patch path must be repository-relative: {path[:120]}")
    if path.startswith('"') or path.endswith('"'):
        raise PatchValidationError("Quoted patch paths are not supported")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise PatchValidationError(f"Patch path contains an unsafe segment: {path[:120]}")
    if any(part == ".git" for part in parts):
        raise PatchValidationError("Patch must not modify files inside .git")
    return "/".join(parts)


def _parse_patch_header_path(raw: str, prefix: str) -> tuple[str | None, str]:
    path = raw.split("\t", 1)[0].strip()
    if not path:
        raise PatchValidationError("Patch file header is missing a path")
    if path == "/dev/null":
        return None, path
    if not path.startswith(prefix):
        raise PatchValidationError(
            f"Patch file header must start with '{prefix}': {path[:120]}"
        )
    relative = _validate_repo_relative_path(path[len(prefix) :])
    return relative, f"{prefix}{relative}"


def validate_unified_diff(raw: str) -> str:
    """Validate and normalize an LLM-generated unified diff, rejecting unsafe paths/features."""
    if not isinstance(raw, str):
        raise PatchValidationError("Patch must be a string")
    if "\x00" in raw:
        raise PatchValidationError("Patch contains a NUL byte")
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = _strip_outer_code_fence(text)
    if not text:
        raise PatchValidationError("Patch is empty")
    lines = text.splitlines()
    if not lines or not lines[0].startswith("diff --git "):
        raise PatchValidationError("Patch must start with a 'diff --git' header")

    for line in lines:
        if any(line.startswith(marker) for marker in _REJECTED_PATCH_MARKERS):
            raise PatchValidationError("Binary patches, renames, and copies are not allowed")
        if line.startswith(("new file mode ", "deleted file mode ", "old mode ", "new mode ")):
            mode = line.rsplit(" ", 1)[-1].strip()
            if mode == "120000":
                raise PatchValidationError("Symlink patches are not allowed")
            if mode not in _ALLOWED_MODES:
                raise PatchValidationError(f"Unsupported file mode in patch: {mode[:20]}")

    diff_git_headers: list[str] = []
    file_pairs: list[tuple[str, str]] = []
    minus_path: str | None = None
    minus_rel: str | None = None
    file_block_open = False
    headers_complete = False
    hunk_count = 0

    for line in lines:
        if line.startswith("diff --git "):
            if file_block_open or minus_path is not None:
                raise PatchValidationError("Incomplete file header before next diff --git")
            diff_git_headers.append(line)
            file_block_open = True
            headers_complete = False
        elif file_block_open and line.startswith("--- "):
            if minus_path is not None:
                raise PatchValidationError("Duplicate --- header in patch file block")
            minus_rel, minus_path = _parse_patch_header_path(line[4:], "a/")
        elif file_block_open and line.startswith("+++ "):
            if minus_path is None:
                raise PatchValidationError("Patch has a +++ header without a matching --- header")
            plus_rel, _ = _parse_patch_header_path(line[4:], "b/")
            if minus_rel is None and plus_rel is None:
                raise PatchValidationError("Patch cannot use /dev/null for both file headers")
            if minus_rel is not None and plus_rel is not None and minus_rel != plus_rel:
                raise PatchValidationError("Patch must not rename or replace files")
            effective = plus_rel or minus_rel
            assert effective is not None
            file_pairs.append(
                (effective, f"diff --git a/{effective} b/{effective}")
            )
            minus_path = None
            minus_rel = None
            file_block_open = False
            headers_complete = True
        elif line.startswith("@@ "):
            if file_block_open or minus_path is not None or not headers_complete:
                raise PatchValidationError("Patch hunk is not attached to a file header")
            if not _HUNK_HEADER_RE.match(line):
                raise PatchValidationError(f"Malformed hunk header: {line[:80]}")
            hunk_count += 1
        elif not file_block_open and not headers_complete:
            raise PatchValidationError("Missing diff --git header before patch content")

    if file_block_open or minus_path is not None:
        raise PatchValidationError("Incomplete file header in patch")
    if not file_pairs:
        raise PatchValidationError("Patch does not contain any file changes")
    if hunk_count == 0:
        raise PatchValidationError("Patch does not contain any hunks")
    if len({path for path, _ in file_pairs}) != len(file_pairs):
        raise PatchValidationError("Patch modifies the same file more than once")

    expected_headers = [header for _, header in file_pairs]
    if sorted(diff_git_headers) != sorted(expected_headers):
        raise PatchValidationError(
            "diff --git headers do not match the unified diff file headers"
        )

    return "\n".join(lines).rstrip("\n") + "\n"


def _summarize_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for error in exc.errors()[:6]:
            location = ".".join(str(part) for part in error.get("loc", ())) or "response"
            message = str(error.get("msg", "invalid value"))[:180]
            parts.append(f"{location}: {message}")
        return "; ".join(parts)[:900]
    return str(exc)[:900]


class DiagnosisOrchestrator:
    """Run the multi-step debugging pipeline for a failed log."""

    def __init__(
        self,
        settings: Settings,
        *,
        retriever: HybridRetriever | None = None,
        parser: LogParser | None = None,
        llm: LLMClient | None = None,
        verifier: PatchVerifier | None = None,
        reporter: GitHubReporter | None = None,
        command_runner: TestCommandRunner | None = None,
    ) -> None:
        self.settings = settings
        self._retriever = retriever
        self._parser = parser or LogParser(
            max_chars=settings.max_log_chars,
            stderr_tail_lines=settings.stderr_tail_lines,
        )
        self._llm = llm
        self._verifier = verifier
        self._reporter = reporter
        self._command_runner = command_runner
        self._lock = threading.RLock()

    def _get_llm(self) -> LLMClient:
        if self._llm is None:
            with self._lock:
                if self._llm is None:
                    self._llm = OpenAICompatibleLLM(self.settings)
        return self._llm

    def _get_retriever(self) -> HybridRetriever:
        if self._retriever is None:
            with self._lock:
                if self._retriever is None:
                    self._retriever = HybridRetriever(self.settings)
        return self._retriever

    def _get_reporter(self) -> GitHubReporter:
        if self._reporter is None:
            with self._lock:
                if self._reporter is None:
                    self._reporter = GitHubReporter(self.settings)
        return self._reporter

    def _get_verifier(self) -> PatchVerifier | None:
        if self._verifier is not None:
            return self._verifier
        if not self.settings.sandbox_enabled:
            return None
        with self._lock:
            if self._verifier is None:
                from app.agent.sandbox import DockerSandboxVerifier

                self._verifier = DockerSandboxVerifier(self.settings)
        return self._verifier

    def _get_command_runner(self) -> TestCommandRunner:
        if self._command_runner is None:
            with self._lock:
                if self._command_runner is None:
                    self._command_runner = TestCommandRunner(self.settings)
        return self._command_runner

    def diagnose(
        self,
        request: DiagnosisRequest,
        *,
        request_id: str | None = None,
        on_stage: StageCallback | None = None,
    ) -> DiagnosisResponse:
        """Execute parsing, retrieval, triage/root-cause/patch generation, and reporting."""
        started = time.perf_counter()
        rid = request_id or uuid.uuid4().hex
        resolved_repo = self.settings.resolve_repo_path(request.repo_path)
        repo_id = repository_id(resolved_repo)

        raw_log = request.raw_log or ""
        stderr = request.stderr
        if not raw_log.strip():
            if not request.test_command:
                raise TestCommandError(
                    "raw_log/log is empty and no test_command was provided for auto-capture"
                )
            captured = self._get_command_runner().run(resolved_repo, request.test_command)
            if captured.passed:
                emit_stage(on_stage, "reporting")
                return build_healthy_response(
                    captured,
                    request_id=rid,
                    repository=repository_display_name(request, resolved_repo),
                )
            captured_request = apply_captured_failure(request, captured)
            raw_log = captured_request.raw_log or ""
            stderr = captured_request.stderr

        if self._llm is None and not self.settings.llm_configured:
            raise ConfigurationError(
                "LLM is not configured. Set LLM_API_KEY (and optionally LLM_BASE_URL and "
                "LLM_MODEL)."
            )

        parsed = self._parser.parse(raw_log, stderr)
        warnings: list[str] = []
        chunks: list[RetrievedChunk] = []

        emit_stage(on_stage, "retrieving")
        try:
            outcome = self._get_retriever().search_with_warnings(
                build_retrieval_query(parsed), repo_id
            )
            chunks = outcome.chunks
            for warning in outcome.warnings:
                self._add_warning(warnings, warning)
        except Exception as exc:
            logger.warning("Retrieval failed before diagnosis: %s", exc)
            self._add_warning(
                warnings,
                f"Retrieval failed: {type(exc).__name__}: {str(exc)[:200]}",
            )

        usage = TokenUsage()
        emit_stage(on_stage, "analyzing")
        triage_outcome = self._call_structured(
            step="triage",
            system_prompt=TRIAGE_SYSTEM_PROMPT,
            user_prompt=build_triage_user_prompt(parsed),
            model_cls=TriageResult,
        )
        usage = add_usage(usage, triage_outcome.usage)
        triage = triage_outcome.value
        model_name = triage_outcome.model

        root_outcome = self._call_structured(
            step="root_cause",
            system_prompt=ROOT_CAUSE_SYSTEM_PROMPT,
            user_prompt=build_root_cause_user_prompt(parsed, triage, chunks),
            model_cls=RootCauseAnalysis,
        )
        usage = add_usage(usage, root_outcome.usage)
        root_cause = root_outcome.value
        model_name = root_outcome.model or model_name

        patch_outcome = self._call_structured(
            step="patch",
            system_prompt=PATCH_SYSTEM_PROMPT,
            user_prompt=build_patch_user_prompt(parsed, triage, root_cause, chunks),
            model_cls=PatchPlan,
        )
        usage = add_usage(usage, patch_outcome.usage)
        patch_plan = patch_outcome.value
        model_name = patch_outcome.model or model_name

        emit_stage(on_stage, "verifying")
        patch: str | None = None
        if patch_plan.patch and patch_plan.patch.strip():
            try:
                patch = validate_unified_diff(patch_plan.patch)
            except PatchValidationError as exc:
                self._add_warning(warnings, f"Generated patch was rejected: {exc}")
                logger.warning("Rejected generated patch: %s", exc)

        remediation_steps = [step.strip() for step in patch_plan.remediation_steps if step.strip()][
            :15
        ]
        if not remediation_steps:
            remediation_steps = [
                "Review the root cause and affected files before applying a manual fix."
            ]

        verification = self._maybe_verify(
            request=request,
            resolved_repo=resolved_repo,
            patch=patch,
            warnings=warnings,
        )

        references = [RetrievedReference.from_chunk(chunk) for chunk in chunks[:12]]
        response = DiagnosisResponse(
            request_id=rid,
            category=triage.category,
            category_confidence=triage.confidence,
            root_cause_confidence=root_cause.confidence,
            summary=triage.summary.strip(),
            root_cause=root_cause.root_cause.strip(),
            explanation=root_cause.explanation.strip(),
            affected_files=root_cause.affected_files,
            patch=patch,
            remediation_steps=remediation_steps,
            verification=verification,
            references=references,
            parsed_log=parsed,
            usage=usage,
            model=model_name or None,
            warnings=list(warnings),
            latency_ms=0.0,
        )

        emit_stage(on_stage, "reporting")
        reporter = self._get_reporter()
        response.latency_ms = round((time.perf_counter() - started) * 1_000, 2)
        response.report_markdown = reporter.format_report(response)

        if request.post_comment:
            try:
                comment_result = reporter.post_comment(
                    response,
                    repository=request.repository or "",
                    pr_number=request.pr_number,
                    issue_number=request.issue_number,
                )
                response.comment_posted = comment_result.posted
                response.comment_url = comment_result.url
            except GitHubReportingError as exc:
                self._add_warning(response.warnings, f"GitHub comment was not posted: {exc}")
                response.report_markdown = reporter.format_report(response)

        response.latency_ms = round((time.perf_counter() - started) * 1_000, 2)
        return response

    def _maybe_verify(
        self,
        *,
        request: DiagnosisRequest,
        resolved_repo: Path,
        patch: str | None,
        warnings: list[str],
    ) -> SandboxResult | None:
        if not request.verify_in_sandbox:
            return None

        command = request.verify_command or ""
        if not patch:
            return SandboxResult(
                status=SandboxStatus.SKIPPED,
                ran=False,
                reason="No safe patch was generated; sandbox verification was not run.",
                command=command,
            )

        verifier = self._get_verifier()
        if verifier is None:
            reason = (
                "Docker sandbox verification is disabled. Set TRACEPILOT_SANDBOX_ENABLED=true "
                "and connect a Docker daemon."
            )
            self._add_warning(warnings, f"Sandbox verification skipped: {reason}")
            return SandboxResult(
                status=SandboxStatus.SKIPPED,
                ran=False,
                reason=reason,
                command=command,
            )

        try:
            return verifier.verify(repo_path=resolved_repo, patch=patch, command=command)
        except Exception as exc:
            reason = f"Sandbox verification error: {type(exc).__name__}: {str(exc)[:300]}"
            logger.warning(reason, exc_info=True)
            self._add_warning(warnings, reason)
            return SandboxResult(
                status=SandboxStatus.ERROR,
                ran=False,
                reason=reason,
                command=command,
            )

    def _call_structured(
        self,
        *,
        step: str,
        system_prompt: str,
        user_prompt: str,
        model_cls: type[T],
    ) -> _CallOutcome[T]:
        usage = TokenUsage()
        model_name = ""
        feedback = ""
        last_error = "unknown validation error"

        for attempt in range(1, MAX_STRUCTURED_ATTEMPTS + 1):
            prompt = user_prompt if not feedback else f"{user_prompt}{feedback}"
            completion: LLMCompletion = self._get_llm().complete_json(
                system_prompt=system_prompt,
                user_prompt=prompt,
            )
            usage = add_usage(usage, completion.usage)
            model_name = completion.model or model_name
            try:
                payload = parse_json_object(completion.text)
                payload = _normalize_affected_file_symbols(payload)
                value = model_cls.model_validate(payload)
                return _CallOutcome(
                    value=value,
                    usage=usage,
                    model=model_name,
                )
            except (ValueError, ValidationError) as exc:
                last_error = _summarize_error(exc)
                logger.warning(
                    "LLM %s response failed validation on attempt %d: %s",
                    step,
                    attempt,
                    last_error,
                )
                feedback = (
                    f"\n\nYour previous {step} response was invalid ({last_error}). "
                    "Return only a corrected JSON object that matches the required schema."
                )

        raise LLMResponseError(
            f"LLM returned invalid {step} output after {MAX_STRUCTURED_ATTEMPTS} attempts: "
            f"{last_error}"
        )

    @staticmethod
    def _add_warning(warnings: list[str], warning: str) -> None:
        if warning and warning not in warnings:
            warnings.append(warning)
