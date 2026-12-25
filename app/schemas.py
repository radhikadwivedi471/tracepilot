"""Pydantic v2 request, response, retrieval, and agent result schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ingestion.github_repos import normalize_github_url, validate_github_ref


class FailureCategory(StrEnum):
    DEPENDENCY = "dependency"
    CUDA_OOM = "cuda_oom"
    TENSOR_SHAPE_MISMATCH = "tensor_shape_mismatch"
    CONFIG_ENV = "config_env"
    TEST_ASSERTION = "test_assertion"
    LINUX_PERMISSION_PATH = "linux_permission_path"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return {
            FailureCategory.DEPENDENCY: "Dependency",
            FailureCategory.CUDA_OOM: "CUDA / OOM",
            FailureCategory.TENSOR_SHAPE_MISMATCH: "Tensor Shape Mismatch",
            FailureCategory.CONFIG_ENV: "Config / Environment",
            FailureCategory.TEST_ASSERTION: "Test Assertion",
            FailureCategory.LINUX_PERMISSION_PATH: "Linux Permission / Path",
            FailureCategory.UNKNOWN: "Unknown",
        }[self]


class SourceType(StrEnum):
    CODE = "code"
    RUNBOOK = "runbook"


class SandboxStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ERROR = "error"


class DiagnosisStatus(StrEnum):
    DIAGNOSED = "diagnosed"
    HEALTHY = "healthy"


class CommandRunStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


class TracePilotModel(BaseModel):
    """Strict base model for internal and API-facing structured data."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _validate_github_ref_field(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("github_ref must be a string")
    return validate_github_ref(value)


class TestCommandResult(TracePilotModel):
    """Structured outcome of an auto-captured test command run."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    status: CommandRunStatus
    command: str = Field(min_length=1, max_length=2000)
    exit_code: int
    duration_seconds: float = Field(ge=0.0)
    output_summary: str = Field(default="", max_length=1000)
    stdout: str = Field(default="", max_length=20_000)
    stderr: str = Field(default="", max_length=20_000)


class LLMResultModel(BaseModel):
    """Tolerant base model for JSON returned by an LLM provider."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class StackFrame(TracePilotModel):
    file: str = Field(min_length=1, max_length=1000)
    line: int | None = Field(default=None, ge=1)
    function: str | None = Field(default=None, max_length=300)
    code: str | None = Field(default=None, max_length=1000)


class ParsedLog(TracePilotModel):
    raw_chars: int = Field(ge=0)
    sanitized_chars: int = Field(ge=0)
    was_truncated: bool = False
    secrets_redacted: int = Field(default=0, ge=0)
    exit_code: int | None = None
    exceptions: list[str] = Field(default_factory=list, max_length=30)
    stack_frames: list[StackFrame] = Field(default_factory=list, max_length=80)
    error_lines: list[str] = Field(default_factory=list, max_length=40)
    referenced_files: list[str] = Field(default_factory=list, max_length=50)
    stderr_tail: str = Field(default="", max_length=120_000)
    cuda_oom_details: list[str] = Field(default_factory=list, max_length=15)
    shape_mismatch_details: list[str] = Field(default_factory=list, max_length=15)
    missing_modules: list[str] = Field(default_factory=list, max_length=25)
    missing_env_vars: list[str] = Field(default_factory=list, max_length=25)
    category_hints: list[FailureCategory] = Field(default_factory=list)
    sanitized_log: str = Field(default="", exclude=True, repr=False)


class TokenUsage(TracePilotModel):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    calls: int = Field(default=0, ge=0)


class AffectedFile(TracePilotModel):
    path: str = Field(min_length=1, max_length=500)
    reason: str = Field(default="", max_length=1000)
    symbols: list[str] = Field(default_factory=list, max_length=20)
    lines: list[int] = Field(default_factory=list, max_length=50)

    @field_validator("path")
    @classmethod
    def _normalize_path(cls, value: str) -> str:
        normalized = value.replace("\\", "/").strip()
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if "\x00" in normalized:
            raise ValueError("path contains an invalid character")
        return normalized


class TriageResult(LLMResultModel):
    category: FailureCategory
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str = Field(min_length=1, max_length=800)
    key_signals: list[str] = Field(default_factory=list, max_length=10)


class RootCauseAnalysis(LLMResultModel):
    root_cause: str = Field(min_length=1, max_length=2000)
    explanation: str = Field(min_length=1, max_length=8000)
    affected_files: list[AffectedFile] = Field(default_factory=list, max_length=15)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list, max_length=15)


class PatchPlan(LLMResultModel):
    patch: str = Field(default="", max_length=150_000)
    remediation_steps: list[str] = Field(min_length=1, max_length=15)
    commit_message: str | None = Field(default=None, max_length=200)
    verification_notes: str | None = Field(default=None, max_length=1500)


class ChunkMetadata(TracePilotModel):
    source_type: SourceType
    repo_id: str = Field(min_length=1, max_length=128)
    path: str = Field(min_length=1, max_length=1000)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str = Field(default="", max_length=300)
    kind: str = Field(default="window", max_length=50)
    language: str = Field(default="text", max_length=50)
    content_hash: str = Field(default="", max_length=64)


class RetrievedChunk(TracePilotModel):
    chunk_id: str
    content: str
    metadata: ChunkMetadata
    rrf_score: float = Field(ge=0.0)
    dense_rank: int | None = Field(default=None, ge=1)
    bm25_rank: int | None = Field(default=None, ge=1)


class RetrievedReference(TracePilotModel):
    source_type: SourceType
    path: str
    start_line: int
    end_line: int
    symbol: str = ""
    kind: str = "window"
    rrf_score: float = Field(ge=0.0)
    dense_rank: int | None = None
    bm25_rank: int | None = None

    @classmethod
    def from_chunk(cls, chunk: RetrievedChunk) -> RetrievedReference:
        return cls(
            source_type=chunk.metadata.source_type,
            path=chunk.metadata.path,
            start_line=chunk.metadata.start_line,
            end_line=chunk.metadata.end_line,
            symbol=chunk.metadata.symbol,
            kind=chunk.metadata.kind,
            rrf_score=round(chunk.rrf_score, 6),
            dense_rank=chunk.dense_rank,
            bm25_rank=chunk.bm25_rank,
        )


class SandboxResult(TracePilotModel):
    status: SandboxStatus
    ran: bool = False
    patch_applied: bool | None = None
    exit_code: int | None = None
    container_exit_code: int | None = None
    timed_out: bool = False
    duration_seconds: float = Field(default=0.0, ge=0.0)
    reason: str | None = Field(default=None, max_length=2000)
    command: str | None = Field(default=None, max_length=1000)
    image: str | None = Field(default=None, max_length=300)
    stdout: str = Field(default="", max_length=100_000)
    stderr: str = Field(default="", max_length=100_000)


class DiagnosisRequest(TracePilotModel):
    log: str | None = Field(default=None, max_length=2_000_000)
    raw_log: str | None = Field(default=None, max_length=2_000_000)
    stderr: str | None = Field(default=None, max_length=1_000_000)
    repo_path: str = Field(default=".", min_length=1, max_length=4096)
    github_url: str | None = Field(default=None, max_length=2048)
    github_ref: str | None = Field(default=None, max_length=120)
    test_command: str | None = Field(default=None, max_length=1000)
    verify_command: str | None = Field(default=None, max_length=1000)
    verify_in_sandbox: bool = False
    repository: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
        description="GitHub repository in owner/name form.",
    )
    pr_number: int | None = Field(default=None, ge=1)
    issue_number: int | None = Field(default=None, ge=1)
    post_comment: bool = False

    @field_validator("log", "raw_log")
    @classmethod
    def _clean_log_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.replace("\x00", "")

    @field_validator("stderr")
    @classmethod
    def _empty_stderr_is_none(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.replace("\x00", "")

    @field_validator("test_command")
    @classmethod
    def _clean_test_command(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if "\x00" in value or "\n" in value or "\r" in value:
            raise ValueError("test_command must be a single-line shell command")
        return value.strip()

    @field_validator("verify_command")
    @classmethod
    def _empty_command_is_none(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if "\x00" in value or "\n" in value or "\r" in value:
            raise ValueError("verify_command must be a single-line shell command")
        return value.strip()

    @field_validator("github_url")
    @classmethod
    def _normalize_github_repo_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_github_url(value)

    @field_validator("github_ref", mode="before")
    @classmethod
    def _validate_github_ref_value(cls, value: object) -> str | None:
        return _validate_github_ref_field(value)

    @field_validator("repository")
    @classmethod
    def _repository_has_valid_segments(cls, value: str | None) -> str | None:
        if value is None:
            return None
        owner, name = value.split("/", 1)
        if owner in {".", ".."} or name in {".", ".."}:
            raise ValueError("repository contains an invalid path segment")
        return value

    @model_validator(mode="after")
    def _resolve_log_inputs(self) -> DiagnosisRequest:
        raw = self.raw_log
        legacy = self.log
        if (
            raw is not None
            and legacy is not None
            and raw.strip()
            and legacy.strip()
            and raw != legacy
        ):
            raise ValueError("Specify only one of raw_log or log")
        source = raw if raw is not None and raw.strip() else legacy
        effective = source or ""
        self.raw_log = effective
        self.log = effective
        if not effective.strip() and not self.test_command:
            raise ValueError(
                "raw_log/log must contain at least one non-whitespace character "
                "unless test_command is provided"
            )
        return self

    @model_validator(mode="after")
    def _validate_verified_and_reporting_requests(self) -> DiagnosisRequest:
        if self.verify_in_sandbox and not self.verify_command:
            raise ValueError("verify_in_sandbox requires verify_command")
        if self.post_comment:
            if not self.repository:
                raise ValueError("post_comment requires repository in owner/name form")
            if self.pr_number is None and self.issue_number is None:
                raise ValueError("post_comment requires pr_number or issue_number")
            if self.pr_number is not None and self.issue_number is not None:
                raise ValueError("Specify only one of pr_number or issue_number")
        return self


class DiagnosisResponse(TracePilotModel):
    request_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: DiagnosisStatus = DiagnosisStatus.DIAGNOSED
    healthy: bool = False
    repository: str | None = None
    command_result: TestCommandResult | None = None
    category: FailureCategory
    category_confidence: float = Field(ge=0.0, le=1.0)
    root_cause_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str
    root_cause: str
    explanation: str
    affected_files: list[AffectedFile] = Field(default_factory=list)
    patch: str | None = None
    remediation_steps: list[str] = Field(default_factory=list)
    verification: SandboxResult | None = None
    report_markdown: str | None = None
    comment_url: str | None = None
    comment_posted: bool = False
    references: list[RetrievedReference] = Field(default_factory=list)
    parsed_log: ParsedLog
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model: str | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    warnings: list[str] = Field(default_factory=list)


class IndexRequest(TracePilotModel):
    repo_path: str = Field(default=".", min_length=1, max_length=4096)
    github_url: str | None = Field(default=None, max_length=2048)
    github_ref: str | None = Field(default=None, max_length=120)
    include_runbooks: bool = True

    @field_validator("github_url")
    @classmethod
    def _normalize_github_repo_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_github_url(value)

    @field_validator("github_ref", mode="before")
    @classmethod
    def _validate_github_ref_value(cls, value: object) -> str | None:
        return _validate_github_ref_field(value)


class IndexResponse(TracePilotModel):
    repo_id: str
    files_indexed: int = Field(ge=0)
    code_chunks: int = Field(ge=0)
    runbook_chunks: int = Field(ge=0)
    removed_chunks: int = Field(ge=0)
    duration_seconds: float = Field(ge=0.0)


class GitHubCommentResult(TracePilotModel):
    posted: bool = False
    url: str | None = None
    status_code: int | None = None
    message: str = ""


class HealthResponse(TracePilotModel):
    status: Literal["ok"] = "ok"
    app: str
    version: str
    llm_configured: bool
    github_configured: bool
    sandbox_enabled: bool
    auth_enabled: bool


class ErrorResponse(TracePilotModel):
    detail: str
    code: str = "tracepilot_error"
    request_id: str | None = None
