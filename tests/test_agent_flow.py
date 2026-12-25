"""Phase 3 tests for the LLM gateway, orchestrator, diff safety, and GitHub reporting."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.agent.auto_capture import CapturedFailure
from app.agent.llm import LLMCompletion, OpenAICompatibleLLM, parse_json_object
from app.agent.orchestrator import DiagnosisOrchestrator, validate_unified_diff
from app.agent.prompts import PATCH_SYSTEM_PROMPT, build_patch_user_prompt
from app.config import Settings
from app.errors import (
    ConfigurationError,
    GitHubReportingError,
    LLMError,
    LLMResponseError,
    PatchValidationError,
)
from app.errors import TestCommandError as CommandFailureError
from app.ingestion.repo_indexer import repository_id
from app.integrations.github_reporter import MAX_COMMENT_CHARS, GitHubReporter
from app.rag.retriever import RetrievalOutcome
from app.schemas import (
    AffectedFile,
    ChunkMetadata,
    CommandRunStatus,
    DiagnosisRequest,
    DiagnosisResponse,
    DiagnosisStatus,
    FailureCategory,
    GitHubCommentResult,
    ParsedLog,
    RetrievedChunk,
    RetrievedReference,
    RootCauseAnalysis,
    SandboxResult,
    SandboxStatus,
    SourceType,
    TokenUsage,
    TriageResult,
)

TENSOR_LOG = (
    "Traceback (most recent call last):\n"
    '  File "app/model.py", line 12, in forward\n'
    "    x = self.fc1(x)\n"
    "RuntimeError: mat1 and mat2 shapes cannot be multiplied (32x128 and 64x10)\n"
)

TRIAGE_PAYLOAD = {
    "category": "tensor_shape_mismatch",
    "confidence": 0.93,
    "summary": "Linear layer receives wrong input width.",
    "key_signals": ["mat1 and mat2 shapes cannot be multiplied"],
}

ROOT_CAUSE_PAYLOAD = {
    "root_cause": "The flattener preserves a feature width of 128 while fc1 expects 64.",
    "explanation": "The reshape before fc1 keeps the wrong feature count.",
    "affected_files": [
        {
            "path": "app/model.py",
            "reason": "Reshape width does not match fc1.in_features.",
            "symbols": ["Net.forward"],
            "lines": [12],
        }
    ],
    "confidence": 0.88,
    "evidence": ["Shape error at fc1 call in app/model.py"],
}


def _valid_diff(path: str = "app/model.py") -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -10,3 +10,3 @@\n"
        "         x = x.view(x.size(0), -1)\n"
        "-        x = self.fc1(x)\n"
        "+        x = self.fc1(x.to(self.fc1.weight.dtype))\n"
        "         return x\n"
    )


def _patch_payload(patch: str | None = None) -> dict[str, Any]:
    return {
        "patch": _valid_diff() if patch is None else patch,
        "remediation_steps": [
            "Cast the reshaped tensor to the fc1 weight dtype.",
            "Run pytest -q tests/test_model.py.",
        ],
        "commit_message": "fix: align tensor dtype before first linear layer",
        "verification_notes": "Run the model test in a clean container.",
    }


def _completion(payload: Any, *, model: str = "fake-model") -> LLMCompletion:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return LLMCompletion(
        text=text,
        usage=TokenUsage(
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            calls=1,
        ),
        model=model,
    )


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": None,
        "llm_base_url": None,
        "github_token": None,
        "api_auth_token": None,
        "allowed_repo_roots": str(tmp_path),
        "chroma_dir": tmp_path / "chroma",
        "runbooks_dir": tmp_path / "runbooks",
    }
    defaults.update(overrides)
    return Settings(**defaults)


class ScriptedLLM:
    def __init__(self, script: list[LLMCompletion | Exception]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, str]] = []

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> LLMCompletion:
        self.calls.append({"system": system_prompt, "user": user_prompt})
        if not self.script:
            raise AssertionError("LLM was called more times than scripted")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class StubRetriever:
    def __init__(
        self,
        chunks: list[RetrievedChunk] | None = None,
        *,
        warnings: list[str] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.chunks = chunks or []
        self.warnings = warnings or []
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def search_with_warnings(self, query: str, repo_id: str) -> RetrievalOutcome:
        self.calls.append((query, repo_id))
        if self.error is not None:
            raise self.error
        return RetrievalOutcome(chunks=self.chunks, warnings=self.warnings)


class FakeVerifier:
    def __init__(
        self,
        *,
        result: SandboxResult | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def verify(self, *, repo_path: Path, patch: str, command: str) -> SandboxResult:
        self.calls.append(
            {"repo_path": repo_path, "patch": patch, "command": command}
        )
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result
        return SandboxResult(
            status=SandboxStatus.PASSED,
            ran=True,
            patch_applied=True,
            exit_code=0,
            container_exit_code=0,
            duration_seconds=1.25,
            command=command,
            image="tracepilot:latest",
        )


class RecordingReporter:
    def __init__(
        self,
        *,
        post_result: GitHubCommentResult | None = None,
        post_error: Exception | None = None,
    ) -> None:
        self.post_result = post_result or GitHubCommentResult(
            posted=True,
            url="https://github.com/octo/repo/pull/7#issuecomment-42",
            status_code=201,
            message="posted",
        )
        self.post_error = post_error
        self.format_calls: list[DiagnosisResponse] = []
        self.post_calls: list[dict[str, Any]] = []

    def format_report(self, response: DiagnosisResponse) -> str:
        self.format_calls.append(response)
        return f"# TracePilot Diagnosis\n\nreport attempt {len(self.format_calls)}"

    def post_comment(
        self,
        response: DiagnosisResponse,
        *,
        repository: str,
        pr_number: int | None = None,
        issue_number: int | None = None,
    ) -> GitHubCommentResult:
        self.post_calls.append(
            {
                "response": response,
                "repository": repository,
                "pr_number": pr_number,
                "issue_number": issue_number,
            }
        )
        if self.post_error is not None:
            raise self.post_error
        return self.post_result


def _chunk(repo_path: Path) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id="chunk-1",
        content="class Net:\n    def forward(self, x):\n        x = x.view(x.size(0), -1)\n        return self.fc1(x)",
        metadata=ChunkMetadata(
            source_type=SourceType.CODE,
            repo_id=repository_id(repo_path.resolve()),
            path="app/model.py",
            start_line=10,
            end_line=14,
            symbol="Net.forward",
            kind="function",
            language="python",
            content_hash="hash-1",
        ),
        rrf_score=0.031,
        dense_rank=1,
        bm25_rank=2,
    )


class FakeCommandRunner:
    def __init__(
        self,
        *,
        captured: CapturedFailure | None = None,
        error: Exception | None = None,
    ) -> None:
        self.captured = captured
        self.error = error
        self.calls: list[tuple[Path, str]] = []

    def run(self, repo_path: str | Path, command: str) -> CapturedFailure:
        self.calls.append((Path(repo_path), command))
        if self.error is not None:
            raise self.error
        if self.captured is not None:
            return self.captured
        return CapturedFailure(
            command=command,
            exit_code=1,
            stdout=TENSOR_LOG,
            stderr="short test summary",
            duration_seconds=0.1,
        )


def _orchestrator(
    tmp_path: Path,
    *,
    llm: ScriptedLLM,
    retriever: StubRetriever | None = None,
    verifier: FakeVerifier | None = None,
    reporter: RecordingReporter | None = None,
    command_runner: FakeCommandRunner | None = None,
    settings: Settings | None = None,
) -> tuple[DiagnosisOrchestrator, StubRetriever, RecordingReporter]:
    stub_retriever = retriever or StubRetriever()
    recording_reporter = reporter or RecordingReporter()
    orchestrator = DiagnosisOrchestrator(
        settings or _settings(tmp_path),
        retriever=stub_retriever,  # type: ignore[arg-type]
        llm=llm,
        verifier=verifier,  # type: ignore[arg-type]
        reporter=recording_reporter,  # type: ignore[arg-type]
        command_runner=command_runner,  # type: ignore[arg-type]
    )
    return orchestrator, stub_retriever, recording_reporter


def _happy_script() -> list[LLMCompletion]:
    return [
        _completion(TRIAGE_PAYLOAD),
        _completion(ROOT_CAUSE_PAYLOAD),
        _completion(_patch_payload()),
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 2}\n```', {"a": 2}),
        ('Here is the result:\n{"a": 3, "b": {"c": 4}}\nDone.', {"a": 3, "b": {"c": 4}}),
        ('\ufeff  {"ok": true}  ', {"ok": True}),
    ],
)
def test_parse_json_object_extracts_objects(text: str, expected: dict[str, Any]) -> None:
    assert parse_json_object(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "no braces here", "[1, 2]", "{broken", '"text"'])
def test_parse_json_object_rejects_invalid_or_non_object(text: str) -> None:
    with pytest.raises(ValueError):
        parse_json_object(text)


def test_patch_prompts_require_grounded_non_empty_unfenced_diff() -> None:
    for required in (
        'The "patch" field MUST NOT be empty',
        "--- a/path/to/file.py\n+++ b/path/to/file.py\n@@ -10,4 +10,5 @@",
        "```diff ... ```",
        "strip any accidental fences",
    ):
        assert required in PATCH_SYSTEM_PROMPT

    parsed = ParsedLog(raw_chars=10, sanitized_chars=10)
    triage = TriageResult.model_validate(TRIAGE_PAYLOAD)
    root_cause = RootCauseAnalysis.model_validate(ROOT_CAUSE_PAYLOAD)
    user_prompt = build_patch_user_prompt(parsed, triage, root_cause, [])
    assert "patch MUST NOT be empty" in user_prompt
    assert "strip any ```diff ... ``` fences" in user_prompt


class _FakeCompletions:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def test_openai_compatible_llm_sends_messages_and_returns_usage(tmp_path: Path) -> None:
    fake_response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7, total_tokens=18),
        model="reported-model",
    )
    completions = _FakeCompletions(fake_response)
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    settings = _settings(
        tmp_path,
        llm_api_key="test-key",
        llm_model="configured-model",
        llm_temperature=0.2,
        llm_max_output_tokens=2048,
        llm_json_mode=True,
    )

    llm = OpenAICompatibleLLM(settings, client=fake_client)
    result = llm.complete_json(system_prompt="system text", user_prompt="user text")

    assert result.text == '{"ok": true}'
    assert result.model == "reported-model"
    assert result.usage == TokenUsage(
        prompt_tokens=11, completion_tokens=7, total_tokens=18, calls=1
    )
    assert len(completions.calls) == 1
    call = completions.calls[0]
    assert call["model"] == "configured-model"
    assert call["temperature"] == 0.2
    assert call["max_tokens"] == 2048
    assert call["response_format"] == {"type": "json_object"}
    assert call["messages"] == [
        {"role": "system", "content": "system text"},
        {"role": "user", "content": "user text"},
    ]


def test_openai_compatible_llm_handles_text_parts_and_disabled_json_mode(
    tmp_path: Path,
) -> None:
    fake_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=["part one", {"text": " part two"}, SimpleNamespace(text="!")]
                )
            )
        ],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=4, total_tokens=0),
        model=None,
    )
    completions = _FakeCompletions(fake_response)
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    settings = _settings(tmp_path, llm_model="fallback-model", llm_json_mode=False)

    result = OpenAICompatibleLLM(settings, client=fake_client).complete_json(
        system_prompt="s", user_prompt="u"
    )

    assert result.text == "part one part two!"
    assert result.model == "fallback-model"
    assert result.usage.total_tokens == 7
    assert "response_format" not in completions.calls[0]


def test_openai_compatible_llm_maps_failures_to_llm_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not configured"):
        OpenAICompatibleLLM(_settings(tmp_path))

    no_choices = SimpleNamespace(choices=[], usage=None, model="m")
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=_FakeCompletions(no_choices))
    )
    with pytest.raises(LLMError, match="no choices"):
        OpenAICompatibleLLM(_settings(tmp_path), client=client).complete_json(
            system_prompt="s", user_prompt="u"
        )

    failing = _FakeCompletions(error=RuntimeError("upstream unavailable"))
    client = SimpleNamespace(chat=SimpleNamespace(completions=failing))
    with pytest.raises(LLMError, match="LLM request failed: RuntimeError: upstream"):
        OpenAICompatibleLLM(_settings(tmp_path), client=client).complete_json(
            system_prompt="s", user_prompt="u"
        )


def test_validate_unified_diff_normalizes_valid_patch_and_new_file() -> None:
    raw = "```diff\r\n" + _valid_diff().replace("\n", "\r\n") + "```\r\n"
    normalized = validate_unified_diff(raw)
    assert normalized == _valid_diff()
    assert validate_unified_diff("```\n" + _valid_diff() + "```") == _valid_diff()

    new_file = (
        "diff --git a/app/new.py b/app/new.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/app/new.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+x = 1\n"
        "+y = 2\n"
    )
    assert validate_unified_diff(new_file) == new_file

    deleted_file = (
        "diff --git a/app/old.py b/app/old.py\n"
        "deleted file mode 100644\n"
        "--- a/app/old.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-x = 1\n"
    )
    assert validate_unified_diff(deleted_file) == deleted_file


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ("", "empty"),
        ("--- a/app/model.py\n+++ b/app/model.py\n", "must start with"),
        ("diff --git a/app/model.py b/app/model.py\n", "Incomplete file header"),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "without a matching",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/app/model.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "Duplicate",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- /dev/null\n"
            "+++ /dev/null\n@@ -0,0 +1 @@\n+x\n",
            "both file headers",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- /etc/passwd\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "must start with",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/../evil.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "unsafe segment",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/C:\\evil.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "forward slashes",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "new file mode 120000\n"
            "--- /dev/null\n"
            "+++ b/app/model.py\n@@ -0,0 +1 @@\n+target\n",
            "Symlink",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "rename from app/model.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "Binary patches, renames, and copies",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/model.py\n",
            "does not contain any hunks",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/model.py\n"
            "@@ malformed @@\n-x\n+y\n",
            "Malformed hunk header",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/other.py\n@@ -1 +1 @@\n-x\n+y\n",
            "must not rename or replace",
        ),
        (
            "diff --git a/app/other.py b/app/other.py\n"
            "--- a/app/model.py\n"
            "+++ b/app/model.py\n@@ -1 +1 @@\n-x\n+y\n",
            "diff --git headers do not match",
        ),
        (
            "diff --git a/app/model.py b/app/model.py\n"
            "@@ -1 +1 @@\n-x\n+y\n",
            "hunk is not attached",
        ),
    ],
)
def test_validate_unified_diff_rejects_unsafe_or_malformed_patches(
    patch: str, message: str
) -> None:
    with pytest.raises(PatchValidationError, match=message):
        validate_unified_diff(patch)


def test_validate_unified_diff_rejects_same_file_modified_twice() -> None:
    block = _valid_diff()
    with pytest.raises(PatchValidationError, match="more than once"):
        validate_unified_diff(block + block)


def test_diagnose_happy_path_runs_three_steps_and_verifies_patch(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    settings = _settings(tmp_path, allowed_repo_roots=str(repo))
    llm = ScriptedLLM(_happy_script())
    retriever = StubRetriever(
        chunks=[_chunk(repo)],
        warnings=["dense retrieval unavailable; used lexical retrieval"],
    )
    verifier = FakeVerifier()
    orchestrator, _, reporter = _orchestrator(
        tmp_path,
        settings=settings,
        llm=llm,
        retriever=retriever,
        verifier=verifier,
    )
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(repo),
        verify_in_sandbox=True,
        verify_command="pytest -q tests/test_model.py",
    )

    response = orchestrator.diagnose(request, request_id="req-happy")

    assert response.request_id == "req-happy"
    assert response.category == FailureCategory.TENSOR_SHAPE_MISMATCH
    assert response.category_confidence == 0.93
    assert response.root_cause_confidence == 0.88
    assert response.summary == TRIAGE_PAYLOAD["summary"]
    assert response.root_cause == ROOT_CAUSE_PAYLOAD["root_cause"]
    assert [item.path for item in response.affected_files] == ["app/model.py"]
    assert response.patch == _valid_diff().rstrip("\n")
    assert response.remediation_steps == _patch_payload()["remediation_steps"]
    assert response.verification is not None
    assert response.verification.status == SandboxStatus.PASSED
    assert response.verification.ran is True
    assert response.references[0].path == "app/model.py"
    assert response.parsed_log.shape_mismatch_details
    assert response.usage == TokenUsage(
        prompt_tokens=30, completion_tokens=15, total_tokens=45, calls=3
    )
    assert response.model == "fake-model"
    assert response.report_markdown == "# TracePilot Diagnosis\n\nreport attempt 1"
    assert response.comment_posted is False
    assert response.warnings == ["dense retrieval unavailable; used lexical retrieval"]
    assert len(llm.calls) == 3
    assert llm.calls[0]["system"] != llm.calls[1]["system"] != llm.calls[2]["system"]
    assert "mat1 and mat2 shapes" in llm.calls[0]["user"]
    assert "app/model.py" in llm.calls[1]["user"]
    assert len(retriever.calls) == 1
    assert retriever.calls[0][1] == repository_id(repo.resolve())
    assert "shape mismatch" in retriever.calls[0][0].lower()
    assert verifier.calls == [
        {
            "repo_path": repo.resolve(),
            "patch": _valid_diff(),
            "command": "pytest -q tests/test_model.py",
        }
    ]
    assert len(reporter.format_calls) == 1
    assert reporter.post_calls == []


def test_diagnose_emits_ordered_stage_events_with_sync_callback(tmp_path: Path) -> None:
    llm = ScriptedLLM(_happy_script())
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm)
    events: list[tuple[str, str]] = []

    response = orchestrator.diagnose(
        DiagnosisRequest(log=TENSOR_LOG, repo_path=str(tmp_path)),
        on_stage=lambda stage, message: events.append((stage, message)),
    )

    assert [stage for stage, _ in events] == [
        "retrieving",
        "analyzing",
        "verifying",
        "reporting",
    ]
    assert events[0][1] == "Hybrid RAG search..."
    assert events[1][1] == "Synthesizing patch..."
    assert events[2][1]
    assert events[3][1]
    assert response.category == FailureCategory.TENSOR_SHAPE_MISMATCH


def test_diagnose_awaits_async_stage_callback(tmp_path: Path) -> None:
    llm = ScriptedLLM(_happy_script())
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm)
    events: list[str] = []

    async def on_stage(stage: str, message: str) -> None:
        events.append(f"{stage}:{message}")

    response = orchestrator.diagnose(
        DiagnosisRequest(log=TENSOR_LOG, repo_path=str(tmp_path)),
        on_stage=on_stage,
    )

    assert [event.split(":", 1)[0] for event in events] == [
        "retrieving",
        "analyzing",
        "verifying",
        "reporting",
    ]
    assert events[0] == "retrieving:Hybrid RAG search..."
    assert response.patch == _valid_diff().rstrip("\n")


def test_diagnose_strips_fenced_patch_from_json_without_warning(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    fenced_patch = "```diff\n" + _valid_diff().rstrip("\n") + "\n```"
    llm = ScriptedLLM(
        [
            _completion(TRIAGE_PAYLOAD),
            _completion(ROOT_CAUSE_PAYLOAD),
            _completion(_patch_payload(patch=fenced_patch)),
        ]
    )
    orchestrator, _, _ = _orchestrator(
        tmp_path,
        llm=llm,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )

    response = orchestrator.diagnose(
        DiagnosisRequest(log=TENSOR_LOG, repo_path=str(repo))
    )

    assert response.patch == _valid_diff().rstrip("\n")
    assert len(llm.calls) == 3
    assert not any("Generated patch was rejected" in warning for warning in response.warnings)


@pytest.mark.parametrize(
    ("raw_symbols", "expected_symbols"),
    [("Net.forward", ["Net.forward"]), ("  Net.forward  ", ["Net.forward"]), ("", [])],
)
def test_diagnose_normalizes_string_symbols_without_retry(
    tmp_path: Path,
    raw_symbols: str,
    expected_symbols: list[str],
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    affected_file = {
        **ROOT_CAUSE_PAYLOAD["affected_files"][0],
        "symbols": raw_symbols,
    }
    root_payload = {**ROOT_CAUSE_PAYLOAD, "affected_files": [affected_file]}
    llm = ScriptedLLM(
        [
            _completion(TRIAGE_PAYLOAD),
            _completion(root_payload),
            _completion(_patch_payload()),
        ]
    )
    orchestrator, _, _ = _orchestrator(
        tmp_path,
        llm=llm,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )

    response = orchestrator.diagnose(
        DiagnosisRequest(log=TENSOR_LOG, repo_path=str(repo))
    )

    assert response.affected_files[0].symbols == expected_symbols
    assert len(llm.calls) == 3


def test_diagnose_auto_captures_command_when_raw_log_is_empty(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = FakeCommandRunner(
        captured=CapturedFailure(
            command="pytest -q",
            exit_code=1,
            stdout=TENSOR_LOG,
            stderr="short test summary info\n",
            duration_seconds=0.2,
        )
    )
    llm = ScriptedLLM(_happy_script())
    orchestrator, _, _ = _orchestrator(
        tmp_path,
        llm=llm,
        command_runner=runner,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )
    request = DiagnosisRequest(
        raw_log="",
        repo_path=str(repo),
        test_command="pytest -q",
    )

    response = orchestrator.diagnose(request, request_id="req-auto-capture")

    assert runner.calls == [(repo.resolve(), "pytest -q")]
    assert len(llm.calls) == 3
    assert "mat1 and mat2 shapes" in llm.calls[0]["user"]
    assert response.request_id == "req-auto-capture"
    assert response.category == FailureCategory.TENSOR_SHAPE_MISMATCH
    assert response.patch == _valid_diff().rstrip("\n")


def test_diagnose_returns_healthy_without_llm_for_passing_auto_capture(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = FakeCommandRunner(
        captured=CapturedFailure(
            command="pytest -q",
            exit_code=0,
            stdout="collected 12 items\n12 passed in 1.23s\n",
            stderr="",
            duration_seconds=0.42,
        )
    )
    llm = ScriptedLLM([])
    orchestrator, retriever, _ = _orchestrator(
        tmp_path,
        llm=llm,
        command_runner=runner,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )
    request = DiagnosisRequest(
        raw_log="",
        repo_path=str(repo),
        test_command="pytest -q",
    )

    response = orchestrator.diagnose(request, request_id="req-healthy")

    assert response.request_id == "req-healthy"
    assert response.status == DiagnosisStatus.HEALTHY
    assert response.healthy is True
    assert response.repository == "repo"
    assert response.command_result is not None
    assert response.command_result.status == CommandRunStatus.PASSED
    assert response.command_result.command == "pytest -q"
    assert response.command_result.exit_code == 0
    assert response.command_result.duration_seconds == pytest.approx(0.42)
    assert response.command_result.output_summary == "12 passed in 1.23s"
    assert response.summary == "All checks passed — no errors found."
    assert response.report_markdown is not None
    assert "12 passed in 1.23s" in response.report_markdown
    assert runner.calls == [(repo.resolve(), "pytest -q")]
    assert llm.calls == []
    assert retriever.calls == []


def test_diagnose_skips_command_runner_when_log_is_provided(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = FakeCommandRunner(error=AssertionError("command runner should not run"))
    llm = ScriptedLLM(_happy_script())
    orchestrator, _, _ = _orchestrator(
        tmp_path,
        llm=llm,
        command_runner=runner,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(repo),
        test_command="pytest -q",
    )

    response = orchestrator.diagnose(request)

    assert runner.calls == []
    assert response.category == FailureCategory.TENSOR_SHAPE_MISMATCH
    assert len(llm.calls) == 3


def test_diagnose_surfaces_auto_capture_failures_before_calling_llm(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = FakeCommandRunner(
        error=CommandFailureError("test_command timed out after 120 seconds")
    )
    llm = ScriptedLLM([])
    orchestrator, _, _ = _orchestrator(
        tmp_path,
        llm=llm,
        command_runner=runner,
        settings=_settings(tmp_path, allowed_repo_roots=str(repo)),
    )
    request = DiagnosisRequest(
        raw_log="",
        repo_path=str(repo),
        test_command="pytest -q",
    )

    with pytest.raises(CommandFailureError, match="timed out"):
        orchestrator.diagnose(request)

    assert runner.calls == [(repo.resolve(), "pytest -q")]
    assert llm.calls == []


def test_diagnose_repairs_invalid_json_and_skips_sandbox_without_patch(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    llm = ScriptedLLM(
        [
            _completion("not valid json"),
            _completion(TRIAGE_PAYLOAD),
            _completion(ROOT_CAUSE_PAYLOAD),
            _completion(_patch_payload(patch="")),
        ]
    )
    verifier = FakeVerifier()
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, verifier=verifier)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(repo),
        verify_in_sandbox=True,
        verify_command="pytest -q",
    )

    response = orchestrator.diagnose(request)

    assert response.category == FailureCategory.TENSOR_SHAPE_MISMATCH
    assert response.patch is None
    assert response.verification is not None
    assert response.verification.status == SandboxStatus.SKIPPED
    assert response.verification.ran is False
    assert "No safe patch" in (response.verification.reason or "")
    assert response.usage.calls == 4
    assert response.usage.total_tokens == 60
    assert len(llm.calls) == 4
    assert "previous triage response was invalid" in llm.calls[1]["user"]
    assert llm.calls[1]["user"].startswith(llm.calls[0]["user"])
    assert verifier.calls == []


def test_diagnose_raises_after_two_invalid_structured_attempts(tmp_path: Path) -> None:
    llm = ScriptedLLM([_completion("not json"), _completion({"category": "bogus"})])
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm)

    with pytest.raises(LLMResponseError, match="invalid triage output after 2 attempts"):
        orchestrator.diagnose(DiagnosisRequest(log=TENSOR_LOG, repo_path=str(tmp_path)))

    assert len(llm.calls) == 2


def test_diagnose_rejects_unsafe_generated_patch_without_aborting(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM(
        [
            _completion(TRIAGE_PAYLOAD),
            _completion(ROOT_CAUSE_PAYLOAD),
            _completion(_patch_payload(patch=_valid_diff("../escape.py"))),
        ]
    )
    verifier = FakeVerifier()
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, verifier=verifier)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(tmp_path),
        verify_in_sandbox=True,
        verify_command="pytest -q",
    )

    response = orchestrator.diagnose(request)

    assert response.patch is None
    assert any("Generated patch was rejected" in warning for warning in response.warnings)
    assert response.verification is not None
    assert response.verification.status == SandboxStatus.SKIPPED
    assert verifier.calls == []


def test_diagnose_reports_sandbox_exception_as_error_and_continues(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM(_happy_script())
    verifier = FakeVerifier(error=RuntimeError("docker daemon unavailable"))
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, verifier=verifier)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(tmp_path),
        verify_in_sandbox=True,
        verify_command="pytest -q",
    )

    response = orchestrator.diagnose(request)

    assert response.patch == _valid_diff().rstrip("\n")
    assert response.verification is not None
    assert response.verification.status == SandboxStatus.ERROR
    assert response.verification.ran is False
    assert "RuntimeError: docker daemon unavailable" in (response.verification.reason or "")
    assert any("Sandbox verification error" in warning for warning in response.warnings)
    assert len(verifier.calls) == 1


def test_diagnose_without_sandbox_verifier_warns_and_skips(tmp_path: Path) -> None:
    llm = ScriptedLLM(_happy_script())
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(tmp_path),
        verify_in_sandbox=True,
        verify_command="pytest -q",
    )

    response = orchestrator.diagnose(request)

    assert response.patch == _valid_diff().rstrip("\n")
    assert response.verification is not None
    assert response.verification.status == SandboxStatus.SKIPPED
    assert "Docker sandbox verification is disabled" in (response.verification.reason or "")
    assert any("Sandbox verification skipped" in warning for warning in response.warnings)


def test_diagnose_continues_when_retrieval_raises(tmp_path: Path) -> None:
    llm = ScriptedLLM(_happy_script())
    retriever = StubRetriever(error=RuntimeError("chroma unavailable"))
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, retriever=retriever)

    response = orchestrator.diagnose(DiagnosisRequest(log=TENSOR_LOG, repo_path=str(tmp_path)))

    assert response.references == []
    assert response.patch == _valid_diff().rstrip("\n")
    assert any(
        "Retrieval failed: RuntimeError: chroma unavailable" in warning
        for warning in response.warnings
    )
    assert llm.calls[1]["user"]


def test_diagnose_posts_comment_and_records_result(tmp_path: Path) -> None:
    llm = ScriptedLLM(_happy_script())
    reporter = RecordingReporter()
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, reporter=reporter)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(tmp_path),
        post_comment=True,
        repository="octo/repo",
        issue_number=12,
    )

    response = orchestrator.diagnose(request)

    assert response.comment_posted is True
    assert response.comment_url == reporter.post_result.url
    assert len(reporter.post_calls) == 1
    post_call = reporter.post_calls[0]
    assert post_call["repository"] == "octo/repo"
    assert post_call["issue_number"] == 12
    assert post_call["pr_number"] is None
    assert len(reporter.format_calls) == 1


def test_diagnose_handles_github_failure_as_warning_and_reformats_report(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM(_happy_script())
    reporter = RecordingReporter(
        post_error=GitHubReportingError("GitHub comment failed with HTTP 403: forbidden")
    )
    orchestrator, _, _ = _orchestrator(tmp_path, llm=llm, reporter=reporter)
    request = DiagnosisRequest(
        log=TENSOR_LOG,
        repo_path=str(tmp_path),
        post_comment=True,
        repository="octo/repo",
        pr_number=7,
    )

    response = orchestrator.diagnose(request)

    assert response.comment_posted is False
    assert response.comment_url is None
    assert any(
        "GitHub comment was not posted: GitHub comment failed with HTTP 403: forbidden"
        in warning
        for warning in response.warnings
    )
    assert len(reporter.format_calls) == 2
    assert response.report_markdown == "# TracePilot Diagnosis\n\nreport attempt 2"


def _diagnosis_response(*, patch: str | None = None) -> DiagnosisResponse:
    parsed = ParsedLog(
        raw_chars=120,
        sanitized_chars=120,
        exit_code=1,
        exceptions=["RuntimeError: mat1 and mat2 shapes cannot be multiplied"],
        category_hints=[FailureCategory.TENSOR_SHAPE_MISMATCH],
        stack_frames=[],
    )
    return DiagnosisResponse(
        request_id="req-report",
        category=FailureCategory.TENSOR_SHAPE_MISMATCH,
        category_confidence=0.9,
        root_cause_confidence=0.8,
        summary="Linear layer receives wrong input width.",
        root_cause="The reshape width is incompatible with fc1.",
        explanation="fc1 expects 64 features but receives 128.",
        affected_files=[
            AffectedFile(
                path="app/model.py",
                reason="Reshape width does not match fc1.in_features.",
                symbols=["Net.forward"],
                lines=[12],
            )
        ],
        patch=_valid_diff() if patch is None else patch,
        remediation_steps=["Fix the reshape width.", "Run pytest -q tests/test_model.py."],
        verification=SandboxResult(
            status=SandboxStatus.PASSED,
            ran=True,
            patch_applied=True,
            exit_code=0,
            container_exit_code=0,
            duration_seconds=1.5,
            command="pytest -q tests/test_model.py",
            image="tracepilot:latest",
            stdout="1 passed",
        ),
        references=[
            RetrievedReference(
                source_type=SourceType.CODE,
                path="app/model.py",
                start_line=10,
                end_line=14,
                symbol="Net.forward",
                kind="function",
                rrf_score=0.031,
                dense_rank=1,
                bm25_rank=2,
            )
        ],
        parsed_log=parsed,
        usage=TokenUsage(prompt_tokens=30, completion_tokens=15, total_tokens=45, calls=3),
        model="fake-model",
        latency_ms=1234.5,
        warnings=["retrieval degraded"],
        report_markdown="## TracePilot Diagnosis\n\nbody",
    )


def test_github_reporter_formats_bounded_markdown_and_escapes_fences() -> None:
    reporter = GitHubReporter(_settings(Path(".")))
    response = _diagnosis_response(patch="```\ncode\n```")

    report = reporter.format_report(response)

    assert "## TracePilot Diagnosis" in report
    assert "**Failure category:** Tensor Shape Mismatch" in report
    assert "**Category confidence:** 90%" in report
    assert "**Root-cause confidence:** 80%" in report
    assert "`app/model.py`" in report
    assert "**Status:** `PASSED`" in report
    assert "````diff" in report
    assert "1 passed" in report
    assert "retrieval degraded" in report
    assert "req-report" in report

    long_response = _diagnosis_response(patch="x" * 80_000)
    long_report = reporter.format_report(long_response)
    assert len(long_report) <= MAX_COMMENT_CHARS
    assert "report truncated to fit GitHub comment limits" in long_report


def test_github_reporter_posts_comment_with_auth_header(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            201,
            json={"html_url": "https://github.com/octo/repo/pull/7#issuecomment-42"},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = _settings(
        tmp_path,
        github_token="test-token",
        github_api_url="https://api.github.test",
    )
    reporter = GitHubReporter(settings, http_client=client)
    response = _diagnosis_response()

    result = reporter.post_comment(response, repository="octo/repo", pr_number=7)

    assert result.posted is True
    assert result.url == "https://github.com/octo/repo/pull/7#issuecomment-42"
    assert result.status_code == 201
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://api.github.test/repos/octo/repo/issues/7/comments"
    assert request.headers["authorization"] == "Bearer test-token"
    assert request.headers["x-github-api-version"] == "2022-11-28"
    assert json.loads(request.content)["body"] == response.report_markdown


def test_github_reporter_retries_transient_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    attempts = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(
                503,
                headers={"Retry-After": "0"},
                json={"message": "service unavailable"},
            )
        return httpx.Response(200, json={"html_url": "https://github.com/comment/1"})

    monkeypatch.setattr(
        "app.integrations.github_reporter.time.sleep",
        lambda seconds: sleeps.append(seconds),
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))
    reporter = GitHubReporter(
        _settings(tmp_path, github_token="token"), http_client=client
    )

    result = reporter.post_comment(_diagnosis_response(), repository="octo/repo", issue_number=3)

    assert result.posted is True
    assert attempts["count"] == 2
    assert sleeps == [0.0]


def test_github_reporter_does_not_retry_permanent_errors(tmp_path: Path) -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(422, json={"message": "Validation Failed"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reporter = GitHubReporter(
        _settings(tmp_path, github_token="token"), http_client=client
    )

    with pytest.raises(GitHubReportingError, match="HTTP 422: Validation Failed"):
        reporter.post_comment(_diagnosis_response(), repository="octo/repo", pr_number=1)
    assert attempts["count"] == 1


def test_github_reporter_validates_configuration_and_targets(tmp_path: Path) -> None:
    never_called = httpx.Client(
        transport=httpx.MockTransport(lambda request: pytest.fail("unexpected HTTP call"))
    )
    response = _diagnosis_response()

    with pytest.raises(GitHubReportingError, match="not configured"):
        GitHubReporter(_settings(tmp_path), http_client=never_called).post_comment(
            response, repository="octo/repo", pr_number=1
        )

    reporter = GitHubReporter(
        _settings(tmp_path, github_token="token"), http_client=never_called
    )
    with pytest.raises(GitHubReportingError, match="invalid path segment"):
        reporter.post_comment(response, repository="../evil", pr_number=1)
    with pytest.raises(GitHubReportingError, match="owner/name"):
        reporter.post_comment(response, repository="missing-slash", pr_number=1)
    with pytest.raises(GitHubReportingError, match="exactly one"):
        reporter.post_comment(response, repository="octo/repo")
    with pytest.raises(GitHubReportingError, match="exactly one"):
        reporter.post_comment(
            response, repository="octo/repo", pr_number=1, issue_number=2
        )
