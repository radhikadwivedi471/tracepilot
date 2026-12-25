"""Phase 3 API tests for FastAPI wiring, authentication, and error envelopes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.agent.orchestrator import STAGE_MESSAGES
from app.config import Settings
from app.errors import LLMResponseError, RepositoryAccessError
from app.main import create_app
from app.schemas import (
    DiagnosisRequest,
    DiagnosisResponse,
    FailureCategory,
    IndexResponse,
    ParsedLog,
)

SIMPLE_LOG = "ModuleNotFoundError: No module named 'torch'"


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


def _fake_response(request_id: str) -> DiagnosisResponse:
    return DiagnosisResponse(
        request_id=request_id,
        category=FailureCategory.DEPENDENCY,
        category_confidence=0.91,
        root_cause_confidence=0.84,
        summary="A required Python dependency is missing.",
        root_cause="torch is not installed in the environment.",
        explanation="The import fails before any test runs.",
        remediation_steps=["Install torch in the project environment."],
        parsed_log=ParsedLog(raw_chars=47, sanitized_chars=47),
        model="fake-model",
    )


class FakeOrchestrator:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def diagnose(
        self, request: DiagnosisRequest, *, request_id: str | None = None
    ) -> DiagnosisResponse:
        self.calls.append({"request": request, "request_id": request_id})
        if self.error is not None:
            raise self.error
        return _fake_response(request_id or "missing-request-id")


class StreamingOrchestrator(FakeOrchestrator):
    def diagnose(
        self,
        request: DiagnosisRequest,
        *,
        request_id: str | None = None,
        on_stage: Any = None,
    ) -> DiagnosisResponse:
        self.calls.append({"request": request, "request_id": request_id})
        if on_stage is not None:
            for stage in ("retrieving", "analyzing", "verifying", "reporting"):
                on_stage(stage, STAGE_MESSAGES[stage])
        if self.error is not None:
            raise self.error
        return _fake_response(request_id or "missing-request-id")


class FakeIndexer:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def index_repository(
        self, repo_path: str | Path, *, include_runbooks: bool = True
    ) -> IndexResponse:
        self.calls.append(
            {"repo_path": repo_path, "include_runbooks": include_runbooks}
        )
        return IndexResponse(
            repo_id="repo-fake",
            files_indexed=2,
            code_chunks=5,
            runbook_chunks=1 if include_runbooks else 0,
            removed_chunks=0,
            duration_seconds=0.25,
        )


def _client(
    tmp_path: Path,
    *,
    orchestrator: FakeOrchestrator | None = None,
    indexer: FakeIndexer | None = None,
    **settings_overrides: object,
) -> tuple[TestClient, FakeOrchestrator, FakeIndexer]:
    fake_orchestrator = orchestrator or FakeOrchestrator()
    fake_indexer = indexer or FakeIndexer()
    app = create_app(
        _settings(tmp_path, **settings_overrides),
        orchestrator=fake_orchestrator,  # type: ignore[arg-type]
        indexer=fake_indexer,  # type: ignore[arg-type]
    )
    return TestClient(app), fake_orchestrator, fake_indexer


def _parse_sse_frames(body: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        data_lines = [
            line[5:].lstrip() for line in block.splitlines() if line.startswith("data:")
        ]
        if data_lines:
            frames.append(json.loads("\n".join(data_lines)))
    return frames


def test_health_and_root_endpoints(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    with client:
        health = client.get("/healthz")
        root = client.get("/")

    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "app": "TracePilot",
        "version": __version__,
        "llm_configured": False,
        "github_configured": False,
        "sandbox_enabled": False,
        "auth_enabled": False,
    }
    assert health.headers["x-request-id"]
    assert root.status_code == 200


def test_diagnose_and_index_endpoints_work_without_auth_by_default(
    tmp_path: Path,
) -> None:
    client, orchestrator, indexer = _client(tmp_path)
    with client:
        diagnose = client.post(
            "/api/v1/diagnose",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
            headers={"X-Request-ID": "req-flow-123"},
        )
        index = client.post(
            "/api/v1/index",
            json={"repo_path": str(tmp_path), "include_runbooks": False},
        )

    assert diagnose.status_code == 200
    assert diagnose.headers["x-request-id"] == "req-flow-123"
    body = diagnose.json()
    assert body["request_id"] == "req-flow-123"
    assert body["category"] == "dependency"
    assert body["summary"] == "A required Python dependency is missing."
    assert len(orchestrator.calls) == 1
    assert orchestrator.calls[0]["request_id"] == "req-flow-123"
    assert orchestrator.calls[0]["request"].repo_path == str(tmp_path)

    assert index.status_code == 200
    assert index.headers["x-request-id"]
    assert index.json() == {
        "repo_id": "repo-fake",
        "files_indexed": 2,
        "code_chunks": 5,
        "runbook_chunks": 0,
        "removed_chunks": 0,
        "duration_seconds": 0.25,
    }
    assert indexer.calls == [{"repo_path": str(tmp_path), "include_runbooks": False}]


def test_diagnose_stream_emits_stage_and_result_frames(tmp_path: Path) -> None:
    orchestrator = StreamingOrchestrator()
    client, _, _ = _client(tmp_path, orchestrator=orchestrator)
    with client:
        response = client.post(
            "/api/v1/diagnose/stream",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
            headers={"X-Request-ID": "req-stream-123"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-request-id"] == "req-stream-123"
    frames = _parse_sse_frames(response.text)
    stage_frames = [frame for frame in frames if frame["type"] == "stage"]
    assert [frame["stage"] for frame in stage_frames] == [
        "retrieving",
        "analyzing",
        "verifying",
        "reporting",
    ]
    assert [frame["message"] for frame in stage_frames] == [
        STAGE_MESSAGES["retrieving"],
        STAGE_MESSAGES["analyzing"],
        STAGE_MESSAGES["verifying"],
        STAGE_MESSAGES["reporting"],
    ]
    assert all(
        isinstance(frame["elapsed_ms"], (int, float)) and frame["elapsed_ms"] >= 0
        for frame in stage_frames
    )
    assert [frame["elapsed_ms"] for frame in stage_frames] == sorted(
        frame["elapsed_ms"] for frame in stage_frames
    )
    assert frames[-1]["type"] == "result"
    payload = frames[-1]["payload"]
    assert payload["request_id"] == "req-stream-123"
    assert payload["category"] == "dependency"
    assert payload["summary"] == "A required Python dependency is missing."
    assert orchestrator.calls[0]["request_id"] == "req-stream-123"


def test_diagnose_stream_enforces_bearer_auth(tmp_path: Path) -> None:
    orchestrator = StreamingOrchestrator()
    client, _, _ = _client(
        tmp_path,
        orchestrator=orchestrator,
        api_auth_token="stream-secret",
    )
    payload = {"log": SIMPLE_LOG, "repo_path": str(tmp_path)}

    with client:
        missing = client.post("/api/v1/diagnose/stream", json=payload)
        wrong = client.post(
            "/api/v1/diagnose/stream",
            json=payload,
            headers={"Authorization": "Bearer wrong-token"},
        )
        accepted = client.post(
            "/api/v1/diagnose/stream",
            json=payload,
            headers={"Authorization": "Bearer stream-secret"},
        )

    for rejected in (missing, wrong):
        assert rejected.status_code == 401
        assert rejected.headers["content-type"].startswith("application/json")
        assert rejected.json()["code"] == "http_401"
        assert rejected.json()["detail"] == "Invalid or missing API bearer token"
        assert rejected.headers["www-authenticate"] == "Bearer"
    assert len(orchestrator.calls) == 1
    assert accepted.status_code == 200
    assert accepted.headers["content-type"].startswith("text/event-stream")
    assert _parse_sse_frames(accepted.text)[-1]["type"] == "result"


def test_diagnose_stream_uses_validation_error_envelope(tmp_path: Path) -> None:
    client, orchestrator, _ = _client(tmp_path, orchestrator=StreamingOrchestrator())
    with client:
        response = client.post(
            "/api/v1/diagnose/stream",
            json={"unexpected": True},
        )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert body["code"] == "request_validation_error"
    assert body["request_id"] == response.headers["x-request-id"]
    assert orchestrator.calls == []


def test_diagnose_stream_emits_error_frame_for_domain_failures(tmp_path: Path) -> None:
    error = LLMResponseError("LLM returned invalid triage output after 2 attempts")
    client, _, _ = _client(
        tmp_path,
        orchestrator=StreamingOrchestrator(error=error),
    )
    with client:
        response = client.post(
            "/api/v1/diagnose/stream",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
            headers={"X-Request-ID": "req-stream-error"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-request-id"] == "req-stream-error"
    frames = _parse_sse_frames(response.text)
    assert frames[-1] == {
        "type": "error",
        "detail": str(error),
        "code": "llm_invalid_response",
    }
    assert any(frame["type"] == "stage" for frame in frames)


def test_diagnose_stream_hides_unexpected_error_details(tmp_path: Path) -> None:
    client, _, _ = _client(
        tmp_path,
        orchestrator=StreamingOrchestrator(
            error=RuntimeError("database password=super-secret-value")
        ),
    )
    with client:
        response = client.post(
            "/api/v1/diagnose/stream",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
        )

    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    assert frames[-1] == {
        "type": "error",
        "detail": "Internal server error",
        "code": "internal_error",
    }
    assert "super-secret-value" not in response.text


def test_invalid_request_id_header_is_replaced(tmp_path: Path) -> None:
    client, orchestrator, _ = _client(tmp_path)
    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
            headers={"X-Request-ID": "invalid id!"},
        )

    assert response.status_code == 200
    request_id = response.headers["x-request-id"]
    assert request_id != "invalid id!"
    assert len(request_id) == 32
    assert orchestrator.calls[0]["request_id"] == request_id


def test_bearer_auth_protects_mutating_endpoints(tmp_path: Path) -> None:
    client, orchestrator, indexer = _client(tmp_path, api_auth_token="top-secret-token")
    payload = {"log": SIMPLE_LOG, "repo_path": str(tmp_path)}

    with client:
        missing = client.post("/api/v1/diagnose", json=payload)
        wrong = client.post(
            "/api/v1/diagnose",
            json=payload,
            headers={"Authorization": "Bearer wrong-token"},
        )
        wrong_scheme = client.post(
            "/api/v1/diagnose",
            json=payload,
            headers={"Authorization": "Basic top-secret-token"},
        )
        accepted = client.post(
            "/api/v1/diagnose",
            json=payload,
            headers={"Authorization": "Bearer top-secret-token"},
        )
        protected_index = client.post("/api/v1/index", json={"repo_path": str(tmp_path)})
        accepted_index = client.post(
            "/api/v1/index",
            json={"repo_path": str(tmp_path)},
            headers={"Authorization": "Bearer top-secret-token"},
        )
        health = client.get("/healthz")

    for rejected in (missing, wrong, wrong_scheme):
        assert rejected.status_code == 401
        assert rejected.headers["www-authenticate"] == "Bearer"
        assert rejected.json()["code"] == "http_401"
        assert rejected.json()["detail"] == "Invalid or missing API bearer token"
        assert rejected.json()["request_id"] == rejected.headers["x-request-id"]
    assert len(orchestrator.calls) == 1
    assert accepted.status_code == 200
    assert orchestrator.calls[0]["request_id"] == accepted.headers["x-request-id"]
    assert protected_index.status_code == 401
    assert accepted_index.status_code == 200
    assert len(indexer.calls) == 1
    assert health.status_code == 200
    assert health.json()["auth_enabled"] is True
    assert health.json()["llm_configured"] is False


def test_request_validation_errors_use_error_envelope(tmp_path: Path) -> None:
    client, orchestrator, _ = _client(tmp_path)
    with client:
        blank_log = client.post("/api/v1/diagnose", json={"log": "   "})
        unknown_field = client.post(
            "/api/v1/diagnose",
            json={"log": SIMPLE_LOG, "unexpected": True},
        )

    assert blank_log.status_code == 422
    assert blank_log.headers["content-type"].startswith("application/json")
    body = blank_log.json()
    assert body["code"] == "request_validation_error"
    assert body["request_id"] == blank_log.headers["x-request-id"]
    assert "log" in body["detail"]
    assert unknown_field.status_code == 422
    assert unknown_field.json()["code"] == "request_validation_error"
    assert orchestrator.calls == []


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (
            LLMResponseError("LLM returned invalid triage output after 2 attempts"),
            502,
            "llm_invalid_response",
        ),
        (
            RepositoryAccessError(
                "Repository path is outside the configured allowed repository roots"
            ),
            403,
            "repository_access_denied",
        ),
    ],
)
def test_domain_errors_are_mapped_to_error_responses(
    tmp_path: Path,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    client, _, _ = _client(tmp_path, orchestrator=FakeOrchestrator(error=error))
    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
        )

    assert response.status_code == status_code
    body = response.json()
    assert body == {
        "detail": str(error),
        "code": code,
        "request_id": response.headers["x-request-id"],
    }


def test_unexpected_errors_do_not_leak_details(tmp_path: Path) -> None:
    orchestrator = FakeOrchestrator(
        error=RuntimeError("database password=super-secret-value")
    )
    app = create_app(
        _settings(tmp_path),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        indexer=FakeIndexer(),  # type: ignore[arg-type]
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/v1/diagnose",
            json={"log": SIMPLE_LOG, "repo_path": str(tmp_path)},
        )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal server error",
        "code": "internal_error",
        "request_id": response.headers["x-request-id"],
    }
    assert "super-secret-value" not in response.text


def test_unknown_route_uses_error_envelope(tmp_path: Path) -> None:
    with _client(tmp_path)[0] as client:
        response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["code"] == "http_404"
    assert response.json()["detail"] == "Not Found"
    assert response.json()["request_id"] == response.headers["x-request-id"]
