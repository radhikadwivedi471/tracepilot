"""Phase 4 tests for the Typer command-line interface."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import cli.tracepilot_cli as cli_module
from app.config import Settings
from app.errors import RepositoryAccessError, SandboxError
from app.schemas import (
    DiagnosisRequest,
    DiagnosisResponse,
    FailureCategory,
    IndexResponse,
    ParsedLog,
)

runner = CliRunner()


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
        "log_level": "CRITICAL",
        "host": "0.0.0.0",
        "port": 8000,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _response(**overrides: Any) -> DiagnosisResponse:
    defaults: dict[str, Any] = {
        "request_id": "req-cli",
        "category": FailureCategory.DEPENDENCY,
        "category_confidence": 0.9,
        "root_cause_confidence": 0.8,
        "summary": "A required Python dependency is missing.",
        "root_cause": "torch is not installed.",
        "explanation": "The import fails before tests run.",
        "remediation_steps": ["Install torch."],
        "parsed_log": ParsedLog(raw_chars=41, sanitized_chars=41),
        "model": "fake-model",
        "report_markdown": "## Diagnosis\n\nRoot cause: missing torch.",
    }
    defaults.update(overrides)
    return DiagnosisResponse(**defaults)


class FakeOrchestrator:
    def __init__(
        self,
        *,
        response: DiagnosisResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.response = response or _response()
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def diagnose(
        self, request: DiagnosisRequest, *, request_id: str | None = None
    ) -> DiagnosisResponse:
        self.calls.append({"request": request, "request_id": request_id})
        if self.error is not None:
            raise self.error
        return self.response


class FakeIndexer:
    def __init__(
        self,
        *,
        result: IndexResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result or IndexResponse(
            repo_id="repo-indexed",
            files_indexed=3,
            code_chunks=7,
            runbook_chunks=0,
            removed_chunks=2,
            duration_seconds=1.25,
        )
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def index_repository(
        self, repo_path: str | Path, *, include_runbooks: bool = True
    ) -> IndexResponse:
        self.calls.append(
            {"repo_path": repo_path, "include_runbooks": include_runbooks}
        )
        if self.error is not None:
            raise self.error
        return self.result


def _patch_settings(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    monkeypatch.setattr(cli_module, "_load_settings", lambda: settings)


def test_top_level_help_lists_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))

    result = runner.invoke(cli_module.app, ["--help"])

    assert result.exit_code == 0
    for command in ("diagnose", "index", "serve"):
        assert command in result.output


def test_diagnose_renders_markdown_and_forwards_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _patch_settings(monkeypatch, settings)
    log_file = tmp_path / "failure.log"
    log_file.write_text("ModuleNotFoundError: No module named 'torch'\n", encoding="utf-8")
    stderr_file = tmp_path / "stderr.txt"
    stderr_file.write_text("ImportError: torch missing\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    orchestrator = FakeOrchestrator(
        response=_response(
            comment_url="https://github.com/owner/repo/pull/7#issuecomment-1",
            comment_posted=True,
        )
    )
    built_with: list[Settings] = []
    monkeypatch.setattr(
        cli_module,
        "_build_orchestrator",
        lambda active: built_with.append(active) or orchestrator,
    )

    result = runner.invoke(
        cli_module.app,
        [
            "diagnose",
            str(log_file),
            "--repo",
            str(repo),
            "--stderr-file",
            str(stderr_file),
            "--verify-command",
            "pytest -q",
            "--sandbox",
            "--repository",
            "owner/repo",
            "--pr-number",
            "7",
            "--post-comment",
        ],
    )

    assert result.exit_code == 0, result.output
    assert built_with == [settings]
    assert len(orchestrator.calls) == 1
    request = orchestrator.calls[0]["request"]
    assert request.log == "ModuleNotFoundError: No module named 'torch'"
    assert request.stderr == "ImportError: torch missing"
    assert request.repo_path == str(repo)
    assert request.verify_command == "pytest -q"
    assert request.verify_in_sandbox is True
    assert request.repository == "owner/repo"
    assert request.pr_number == 7
    assert request.issue_number is None
    assert request.post_comment is True
    assert "## Diagnosis" in result.output
    assert "Root cause: missing torch." in result.output
    assert (
        "GitHub comment: https://github.com/owner/repo/pull/7#issuecomment-1"
        in result.output
    )
    assert "request_id" not in result.output


def test_diagnose_json_output_is_valid_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("ModuleNotFoundError: No module named 'torch'\n", encoding="utf-8")
    orchestrator = FakeOrchestrator()
    monkeypatch.setattr(cli_module, "_build_orchestrator", lambda active: orchestrator)

    result = runner.invoke(
        cli_module.app,
        ["diagnose", str(log_file), "--json"],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["request_id"] == "req-cli"
    assert payload["category"] == "dependency"
    assert payload["report_markdown"].startswith("## Diagnosis")
    assert orchestrator.calls[0]["request"].repo_path == "."
    assert orchestrator.calls[0]["request"].verify_in_sandbox is False


def test_diagnose_invalid_request_exits_2_without_calling_orchestrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("some failure\n", encoding="utf-8")
    orchestrator = FakeOrchestrator()
    monkeypatch.setattr(cli_module, "_build_orchestrator", lambda active: orchestrator)

    result = runner.invoke(
        cli_module.app,
        ["diagnose", str(log_file), "--sandbox"],
    )

    assert result.exit_code == 2
    assert "Error: invalid arguments" in result.output
    assert "verify_in_sandbox requires verify_command" in result.output
    assert orchestrator.calls == []


def test_diagnose_invalid_repository_option_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("some failure\n", encoding="utf-8")
    orchestrator = FakeOrchestrator()
    monkeypatch.setattr(cli_module, "_build_orchestrator", lambda active: orchestrator)

    result = runner.invoke(
        cli_module.app,
        [
            "diagnose",
            str(log_file),
            "--post-comment",
            "--repository",
            "not-a-repo",
            "--pr-number",
            "1",
        ],
    )

    assert result.exit_code == 2
    assert "Error: invalid arguments" in result.output
    assert "repository" in result.output
    assert orchestrator.calls == []


def test_diagnose_whitespace_log_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("   \n\t\n", encoding="utf-8")
    orchestrator = FakeOrchestrator()
    monkeypatch.setattr(cli_module, "_build_orchestrator", lambda active: orchestrator)

    result = runner.invoke(cli_module.app, ["diagnose", str(log_file)])

    assert result.exit_code == 2
    assert "Error: invalid arguments" in result.output
    assert "log" in result.output
    assert orchestrator.calls == []


def test_diagnose_missing_log_file_uses_click_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))

    result = runner.invoke(
        cli_module.app,
        ["diagnose", str(tmp_path / "does-not-exist.log")],
    )

    assert result.exit_code == 2
    assert "does not exist" in result.output


def test_diagnose_domain_error_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("some failure\n", encoding="utf-8")
    orchestrator = FakeOrchestrator(
        error=SandboxError("Docker daemon is unavailable")
    )
    monkeypatch.setattr(cli_module, "_build_orchestrator", lambda active: orchestrator)

    result = runner.invoke(cli_module.app, ["diagnose", str(log_file)])

    assert result.exit_code == 1
    assert "Error: Docker daemon is unavailable" in result.output


def test_diagnose_configuration_error_from_builder_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    log_file = tmp_path / "failure.log"
    log_file.write_text("some failure\n", encoding="utf-8")

    def _raise(active: Settings) -> None:
        raise SandboxError("LLM is not configured")

    monkeypatch.setattr(cli_module, "_build_orchestrator", _raise)

    result = runner.invoke(cli_module.app, ["diagnose", str(log_file)])

    assert result.exit_code == 1
    assert "Error: LLM is not configured" in result.output


def test_index_command_reports_counts_and_passes_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _patch_settings(monkeypatch, settings)
    repo = tmp_path / "repo"
    repo.mkdir()
    indexer = FakeIndexer()
    built_with: list[Settings] = []
    monkeypatch.setattr(
        cli_module, "_build_indexer", lambda active: built_with.append(active) or indexer
    )

    result = runner.invoke(
        cli_module.app,
        ["index", str(repo), "--no-runbooks"],
    )

    assert result.exit_code == 0, result.output
    assert built_with == [settings]
    assert len(indexer.calls) == 1
    recorded = indexer.calls[0]
    assert Path(recorded["repo_path"]) == repo
    assert recorded["include_runbooks"] is False
    assert (
        "Indexed 3 files into 7 code chunks and 0 runbook chunks "
        "(2 stale chunks removed) in 1.25s"
    ) in result.output
    assert "Repository ID: repo-indexed" in result.output


def test_index_command_defaults_to_runbooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    repo = tmp_path / "repo"
    repo.mkdir()
    indexer = FakeIndexer(
        result=IndexResponse(
            repo_id="repo-runbooks",
            files_indexed=1,
            code_chunks=1,
            runbook_chunks=6,
            removed_chunks=0,
            duration_seconds=0.5,
        )
    )
    monkeypatch.setattr(cli_module, "_build_indexer", lambda active: indexer)

    result = runner.invoke(cli_module.app, ["index", str(repo)])

    assert result.exit_code == 0, result.output
    assert indexer.calls[0]["include_runbooks"] is True
    assert "6 runbook chunks" in result.output


def test_index_command_domain_error_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    repo = tmp_path / "repo"
    repo.mkdir()
    indexer = FakeIndexer(
        error=RepositoryAccessError(
            "Repository path is outside the configured allowed repository roots"
        )
    )
    monkeypatch.setattr(cli_module, "_build_indexer", lambda active: indexer)

    result = runner.invoke(cli_module.app, ["index", str(repo)])

    assert result.exit_code == 1
    assert "Error: Repository path is outside" in result.output


def test_serve_passes_explicit_options_to_uvicorn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _patch_settings(monkeypatch, settings)
    fake_app = object()
    created_with: list[Settings] = []
    monkeypatch.setattr(
        cli_module,
        "_create_app",
        lambda active: created_with.append(active) or fake_app,
    )
    import uvicorn

    calls: list[dict[str, Any]] = []

    def fake_run(application: Any, **kwargs: Any) -> None:
        calls.append({"application": application, **kwargs})

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = runner.invoke(
        cli_module.app,
        ["serve", "--host", "127.0.0.1", "--port", "9000", "--log-level", "DEBUG"],
    )

    assert result.exit_code == 0, result.output
    assert created_with == [settings]
    assert calls == [
        {
            "application": fake_app,
            "host": "127.0.0.1",
            "port": 9000,
            "log_level": "debug",
        }
    ]


def test_serve_uses_settings_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, host="0.0.0.0", port=8123, log_level="WARNING")
    _patch_settings(monkeypatch, settings)
    fake_app = object()
    monkeypatch.setattr(cli_module, "_create_app", lambda active: fake_app)
    import uvicorn

    calls: list[dict[str, Any]] = []

    def fake_run(application: Any, **kwargs: Any) -> None:
        calls.append({"application": application, **kwargs})

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = runner.invoke(cli_module.app, ["serve"])

    assert result.exit_code == 0, result.output
    assert calls == [
        {
            "application": fake_app,
            "host": "0.0.0.0",
            "port": 8123,
            "log_level": "warning",
        }
    ]


@pytest.mark.parametrize("port", ["0", "65536", "-1"])
def test_serve_rejects_invalid_port(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    port: str,
) -> None:
    _patch_settings(monkeypatch, _settings(tmp_path))
    called = False

    def fake_create(active: Settings) -> Any:
        nonlocal called
        called = True
        return object()

    monkeypatch.setattr(cli_module, "_create_app", fake_create)

    result = runner.invoke(cli_module.app, ["serve", "--port", port])

    assert result.exit_code == 2
    assert "port must be between 1 and 65535" in result.output
    assert called is False
