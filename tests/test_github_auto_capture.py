"""Tests for GitHub URL cloning, auto-capture, and their API integration."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent.auto_capture import (
    CapturedFailure,
    apply_captured_failure,
    build_command_result,
    build_healthy_response,
)
from app.agent.auto_capture import TestCommandRunner as CommandRunner
from app.agent.orchestrator import STAGE_MESSAGES
from app.config import Settings
from app.errors import RepositoryAccessError, RepositoryCloneError
from app.errors import TestCommandError as CommandFailureError
from app.ingestion.github_repos import (
    GitHubRepoCloner,
    normalize_github_url,
    parse_github_url,
    validate_github_ref,
)
from app.main import create_app
from app.schemas import (
    DiagnosisRequest,
    DiagnosisResponse,
    FailureCategory,
    IndexRequest,
    IndexResponse,
    ParsedLog,
)


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": None,
        "llm_base_url": None,
        "github_token": None,
        "api_auth_token": None,
        "allowed_repo_roots": str(tmp_path),
        "cloned_repos_dir": tmp_path / "clones",
        "chroma_dir": tmp_path / "chroma",
        "runbooks_dir": tmp_path / "runbooks",
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            "https://github.com/octocat/Hello-World",
            "https://github.com/octocat/Hello-World",
        ),
        (
            "https://github.com/octocat/Hello-World/",
            "https://github.com/octocat/Hello-World",
        ),
        (
            "https://www.github.com/octocat/Hello-World.git",
            "https://github.com/octocat/Hello-World",
        ),
        (
            "  HTTPS://GitHub.com/Octo/Repo.GIT  ",
            "https://github.com/Octo/Repo",
        ),
    ],
)
def test_parse_github_url_accepts_and_canonicalizes_public_urls(
    url: str, canonical: str
) -> None:
    repo = parse_github_url(url)

    assert repo.owner in {"octocat", "Octo"}
    assert repo.clone_url == canonical
    assert normalize_github_url(url) == canonical


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "http://github.com/octocat/Hello-World",
        "git@github.com:octocat/Hello-World.git",
        "ssh://git@github.com/octocat/Hello-World.git",
        "https://user:pass@github.com/octocat/Hello-World",
        "https://github.com:443/octocat/Hello-World",
        "https://github.com/octocat/Hello-World?tab=readme",
        "https://github.com/octocat/Hello-World?",
        "https://github.com/octocat/Hello-World#readme",
        "https://github.com/octocat/Hello%2FWorld",
        r"https://github.com/octocat/Hello\World",
        "https://github.com/octocat/Hello World",
        "https://github.com/octocat/Hello-World/tree/main",
        "https://github.com//octocat/Hello-World",
        "https://github.com/octocat//Hello-World",
        "https://github.com/octocat/Hello-World//",
        "https://github.com/octocat/Hello-World.",
        "https://github.com/octocat",
        "https://github.com/octocat/..",
        "https://github.com/./Hello-World",
        "https://github.com/octocat/.git",
        "https://gitlab.com/octocat/Hello-World",
        "https://github.com.evil.test/octocat/Hello-World",
        "https://github.com/octo\ncat/Hello-World",
        "github.com/octocat/Hello-World",
    ],
)
def test_parse_github_url_rejects_unsafe_or_unsupported_urls(url: str) -> None:
    with pytest.raises(ValueError, match="github_url"):
        parse_github_url(url)


def test_parse_github_url_rejects_non_strings() -> None:
    with pytest.raises(ValueError, match="string"):
        parse_github_url(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "ref",
    [
        "main",
        "release/v1.2.3",
        "feature/foo_bar",
        "v1.0.0",
        "refs/tags/v1.2.3",
        "dependabot/npm_and_yarn/foo-1.2.3",
    ],
)
def test_github_ref_accepts_safe_branch_and_tag_names(ref: str) -> None:
    assert validate_github_ref(ref) == ref

    index_request = IndexRequest(
        github_url="https://github.com/octo/repo",
        github_ref=ref,
    )
    diagnosis_request = DiagnosisRequest(
        raw_log="boom",
        github_url="https://github.com/octo/repo",
        github_ref=ref,
    )
    assert index_request.github_ref == ref
    assert diagnosis_request.github_ref == ref


@pytest.mark.parametrize(
    "ref",
    [
        "",
        " main",
        "main ",
        "main branch",
        "main\tbranch",
        "main\nbranch",
        "../main",
        "main..evil",
        "feature/../../etc/passwd",
        "-c",
        "--upload-pack=evil",
        "main;rm -rf /",
        "main&&echo pwned",
        "main|cat",
        "$(echo pwned)",
        "`whoami`",
        "main$HOME",
        "main'quote",
        'main"quote',
        r"main\path",
        "a" * 121,
    ],
)
def test_github_ref_rejects_unsafe_values_in_helpers_and_schemas(ref: str) -> None:
    with pytest.raises(ValueError, match="github_ref"):
        validate_github_ref(ref)
    with pytest.raises(ValidationError, match="github_ref"):
        IndexRequest(github_url="https://github.com/octo/repo", github_ref=ref)
    with pytest.raises(ValidationError, match="github_ref"):
        DiagnosisRequest(raw_log="boom", github_ref=ref)


def test_github_ref_schema_rejects_non_string_values() -> None:
    with pytest.raises(ValidationError, match="github_ref"):
        IndexRequest(github_ref=123)  # type: ignore[arg-type]


class FakeGitRunner:
    def __init__(
        self,
        *,
        returncode: int = 0,
        stdout: str = "",
        stderr: str = "",
        error: Exception | None = None,
    ) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.error = error
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.count = 0

    def __call__(self, args: list[str], **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        self.count += 1
        if self.returncode == 0:
            checkout = Path(args[-1])
            checkout.mkdir(parents=True, exist_ok=True)
            (checkout / "version.txt").write_text(f"clone-{self.count}", encoding="utf-8")
        return SimpleNamespace(
            returncode=self.returncode,
            stdout=self.stdout,
            stderr=self.stderr,
        )


def test_cloner_shallow_clones_into_managed_root_and_authorizes_path(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, github_clone_timeout_seconds=33)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)

    result = cloner.clone("https://www.github.com/Octo/Repo.git")

    root = settings.resolved_cloned_repos_dir()
    assert result == (root / "octo--repo").resolve()
    assert (result / "version.txt").read_text(encoding="utf-8") == "clone-1"
    assert [path.name for path in root.iterdir()] == ["octo--repo"]
    assert settings.resolve_repo_path(result) == root / "octo--repo"
    args, kwargs = runner.calls[0]
    assert args[:7] == [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--no-tags",
        "--",
    ]
    assert args[7] == "https://github.com/Octo/Repo"
    assert Path(args[8]).name == "repo"
    assert Path(args[8]).parent.parent == root
    assert "--branch" not in args
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert kwargs["timeout"] == 33
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["check"] is False
    assert kwargs["shell"] is False


def test_cloner_passes_github_ref_as_branch_argument(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)

    result = cloner.clone("https://github.com/octo/repo", github_ref="release/v1.2")

    args, _ = runner.calls[0]
    assert args[:9] == [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--no-tags",
        "--branch",
        "release/v1.2",
        "--",
    ]
    assert args[9] == "https://github.com/octo/repo"
    assert Path(args[10]).name == "repo"
    assert Path(args[10]).parent.parent == settings.resolved_cloned_repos_dir()
    assert result == (settings.resolved_cloned_repos_dir() / "octo--repo").resolve()


def test_cloner_rejects_invalid_github_ref_without_running_git(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)

    with pytest.raises(RepositoryCloneError, match="github_ref"):
        cloner.clone("https://github.com/octo/repo", github_ref="--upload-pack=evil")

    assert runner.calls == []
    assert not settings.resolved_cloned_repos_dir().exists()


def test_cloner_replaces_existing_checkout_cleanly(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)

    first = cloner.clone("https://github.com/octo/repo")
    second = cloner.clone("https://github.com/octo/repo")

    assert first == second
    assert (second / "version.txt").read_text(encoding="utf-8") == "clone-2"
    assert [path.name for path in settings.resolved_cloned_repos_dir().iterdir()] == [
        "octo--repo"
    ]
    assert len(runner.calls) == 2


def test_cloner_preserves_existing_checkout_when_clone_fails(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)
    checkout = cloner.clone("https://github.com/octo/repo")
    runner.returncode = 128
    runner.stderr = "fatal: repository not found"

    with pytest.raises(RepositoryCloneError, match="exit code 128.*repository not found"):
        cloner.clone("https://github.com/octo/repo")

    assert checkout.is_dir()
    assert (checkout / "version.txt").read_text(encoding="utf-8") == "clone-1"
    assert [path.name for path in settings.resolved_cloned_repos_dir().iterdir()] == [
        "octo--repo"
    ]


def test_cloner_rejects_invalid_url_without_running_git(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runner = FakeGitRunner()
    cloner = GitHubRepoCloner(settings, runner=runner)

    with pytest.raises(RepositoryCloneError, match="https://github.com"):
        cloner.clone("http://github.com/octo/repo")

    assert runner.calls == []
    assert not settings.resolved_cloned_repos_dir().exists()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (subprocess.TimeoutExpired(["git", "clone"], 5), "timed out after 120 seconds"),
        (FileNotFoundError("git"), "Git is not installed"),
        (OSError("permission denied"), "Could not start git clone"),
    ],
)
def test_cloner_maps_git_failures_and_cleans_temp_directories(
    tmp_path: Path,
    error: Exception,
    message: str,
) -> None:
    settings = _settings(tmp_path)
    cloner = GitHubRepoCloner(settings, runner=FakeGitRunner(error=error))

    with pytest.raises(RepositoryCloneError, match=message):
        cloner.clone("https://github.com/octo/repo")

    root = settings.resolved_cloned_repos_dir()
    assert root.is_dir()
    assert list(root.iterdir()) == []


def test_cloner_cleans_checkout_when_git_returns_nonzero(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    cloner = GitHubRepoCloner(
        settings,
        runner=FakeGitRunner(returncode=128, stderr="fatal: could not read repository"),
    )

    with pytest.raises(RepositoryCloneError, match="exit code 128"):
        cloner.clone("https://github.com/octo/repo")

    assert list(settings.resolved_cloned_repos_dir().iterdir()) == []


class FakeCommandRunner:
    def __init__(
        self,
        *,
        returncode: int = 1,
        stdout: str = "",
        stderr: str = "",
        error: Exception | None = None,
    ) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.error = error
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            returncode=self.returncode,
            stdout=self.stdout,
            stderr=self.stderr,
        )


def test_test_command_runner_uses_argv_without_shell_and_captures_output(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    settings = _settings(tmp_path, test_command_timeout_seconds=12)
    runner = FakeCommandRunner(
        stdout="AssertionError: expected 1\n",
        stderr="short test summary\n",
    )
    command_runner = CommandRunner(settings, runner=runner)

    captured = command_runner.run(
        repo,
        'pytest -q -k "unit and not slow"; echo SHOULD_NOT_RUN',
    )

    args, kwargs = runner.calls[0]
    assert args == [
        "pytest",
        "-q",
        "-k",
        "unit and not slow;",
        "echo",
        "SHOULD_NOT_RUN",
    ]
    assert kwargs["cwd"] == str(repo.resolve())
    assert kwargs["timeout"] == 12
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["check"] is False
    assert kwargs["shell"] is False
    assert captured.exit_code == 1
    assert captured.stdout == "AssertionError: expected 1\n"
    assert captured.stderr == "short test summary\n"
    assert captured.log == "AssertionError: expected 1\n"
    assert captured.command.startswith("pytest -q")


def test_test_command_runner_executes_real_failing_subprocess(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    executable = sys.executable.replace("\\", "/")
    command = (
        f'"{executable}" -c "import sys; print(\'boom\'); '
        "print('bad detail', file=sys.stderr); sys.exit(3)\""
    )

    captured = CommandRunner(_settings(tmp_path)).run(repo, command)

    assert captured.exit_code == 3
    assert "boom" in captured.stdout
    assert "bad detail" in captured.stderr
    assert "boom" in captured.log


def test_test_command_runner_returns_zero_exit_and_rejects_invalid_commands(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = FakeCommandRunner(returncode=0, stdout="all passed")
    command_runner = CommandRunner(_settings(tmp_path), runner=runner)

    captured = command_runner.run(repo, "pytest -q")

    assert captured.exit_code == 0
    assert captured.passed is True
    assert captured.command == "pytest -q"
    assert captured.stdout == "all passed"
    assert captured.log == "all passed"

    with pytest.raises(CommandFailureError, match="non-empty"):
        command_runner.run(repo, "  ")
    with pytest.raises(CommandFailureError, match="single-line"):
        command_runner.run(repo, "pytest -q\nrm -rf /")
    with pytest.raises(CommandFailureError, match="could not be parsed"):
        command_runner.run(repo, 'pytest "unterminated')
    assert len(runner.calls) == 1


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (subprocess.TimeoutExpired(["pytest"], 12), "timed out after 12 seconds"),
        (FileNotFoundError("missing"), "executable not found: missing"),
        (OSError("not executable"), "Could not run test_command"),
    ],
)
def test_test_command_runner_maps_execution_failures(
    tmp_path: Path,
    error: Exception,
    message: str,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    settings = _settings(tmp_path, test_command_timeout_seconds=12)
    command_runner = CommandRunner(settings, runner=FakeCommandRunner(error=error))

    with pytest.raises(CommandFailureError, match=message):
        command_runner.run(repo, "missing --test")


def test_test_command_runner_enforces_repository_access(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    runner = FakeCommandRunner(returncode=1)
    settings = _settings(tmp_path, allowed_repo_roots=str(tmp_path / "allowed"))
    command_runner = CommandRunner(settings, runner=runner)

    with pytest.raises(RepositoryAccessError, match="outside"):
        command_runner.run(outside, "pytest -q")

    assert runner.calls == []


def test_apply_captured_failure_populates_both_log_fields_and_stderr(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    request = DiagnosisRequest(
        raw_log="",
        repo_path=str(repo),
        test_command="pytest -q",
        stderr="stale stderr",
    )
    captured = CapturedFailure(
        command="pytest -q",
        exit_code=1,
        stdout="AssertionError: boom\n",
        stderr="short test summary\n",
        duration_seconds=0.2,
    )

    updated = apply_captured_failure(request, captured)

    assert updated is not request
    assert updated.raw_log == "AssertionError: boom\n"
    assert updated.log == "AssertionError: boom\n"
    assert updated.stderr == "short test summary\n"
    assert updated.test_command == "pytest -q"
    assert updated.repo_path == str(repo)


def test_apply_captured_failure_clears_stale_stderr_when_none_captured(
    tmp_path: Path,
) -> None:
    request = DiagnosisRequest(
        raw_log="",
        repo_path=str(tmp_path),
        test_command="pytest -q",
        stderr="stale stderr",
    )
    captured = CapturedFailure(
        command="pytest -q",
        exit_code=2,
        stdout="",
        stderr="",
        duration_seconds=0.1,
    )

    updated = apply_captured_failure(request, captured)

    assert updated.raw_log == "test_command failed with exit code 2\n"
    assert updated.log == updated.raw_log
    assert updated.stderr is None


class RecordingCloner:
    def __init__(self, *, target: Path | None = None, error: Exception | None = None) -> None:
        self.target = target
        self.error = error
        self.calls: list[str] = []
        self.refs: list[str | None] = []

    def clone(self, github_url: str, github_ref: str | None = None) -> Path:
        self.calls.append(github_url)
        self.refs.append(github_ref)
        if self.error is not None:
            raise self.error
        if self.target is None:
            raise AssertionError("RecordingCloner requires a target path")
        return self.target


class RecordingCommandRunner:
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
            stdout="AssertionError: auto captured failure\n",
            stderr="short test summary\n",
            duration_seconds=0.01,
        )


class RecordingIndexer:
    def __init__(self, *, error: Exception | None = None) -> None:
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
        return IndexResponse(
            repo_id="repo-fake",
            files_indexed=1,
            code_chunks=1,
            runbook_chunks=1 if include_runbooks else 0,
            removed_chunks=0,
            duration_seconds=0.01,
        )


class RecordingOrchestrator:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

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
        return DiagnosisResponse(
            request_id=request_id or "missing-request-id",
            category=FailureCategory.TEST_ASSERTION,
            category_confidence=0.9,
            root_cause_confidence=0.8,
            summary="An assertion failed.",
            root_cause="The expected value does not match the actual value.",
            explanation="A test assertion fails before the fix is applied.",
            parsed_log=ParsedLog(
                raw_chars=len(request.raw_log or ""),
                sanitized_chars=len(request.raw_log or ""),
            ),
        )


def _api(
    tmp_path: Path,
    *,
    cloner: RecordingCloner | None = None,
    command_runner: RecordingCommandRunner | None = None,
    indexer: RecordingIndexer | None = None,
    orchestrator: RecordingOrchestrator | None = None,
    **settings_overrides: object,
) -> tuple[
    TestClient,
    Settings,
    RecordingCloner,
    RecordingCommandRunner,
    RecordingIndexer,
    RecordingOrchestrator,
]:
    active_cloner = cloner or RecordingCloner()
    active_runner = command_runner or RecordingCommandRunner()
    active_indexer = indexer or RecordingIndexer()
    active_orchestrator = orchestrator or RecordingOrchestrator()
    allowed = tmp_path / "allowed"
    allowed.mkdir(exist_ok=True)
    settings_overrides.setdefault("allowed_repo_roots", str(allowed))
    settings = _settings(tmp_path, **settings_overrides)
    app = create_app(
        settings,
        orchestrator=active_orchestrator,  # type: ignore[arg-type]
        indexer=active_indexer,  # type: ignore[arg-type]
        github_cloner=active_cloner,  # type: ignore[arg-type]
        command_runner=active_runner,  # type: ignore[arg-type]
    )
    return (
        TestClient(app),
        settings,
        active_cloner,
        active_runner,
        active_indexer,
        active_orchestrator,
    )


def test_index_endpoint_clones_github_url_and_indexes_clone(tmp_path: Path) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    client, _, _, _, indexer, _ = _api(tmp_path, cloner=cloner)

    with client:
        response = client.post(
            "/api/v1/index",
            json={
                "github_url": "https://www.github.com/Octo/Repo.git",
                "repo_path": "ignored",
                "include_runbooks": True,
            },
        )

    assert response.status_code == 200
    assert cloner.calls == ["https://github.com/Octo/Repo"]
    assert cloner.refs == [None]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]


def test_index_endpoint_passes_github_ref_to_cloner(tmp_path: Path) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    client, _, _, _, indexer, _ = _api(tmp_path, cloner=cloner)

    with client:
        response = client.post(
            "/api/v1/index",
            json={
                "github_url": "https://github.com/octo/repo",
                "github_ref": "release/v1.2.3",
            },
        )

    assert response.status_code == 200
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert cloner.refs == ["release/v1.2.3"]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]


def test_index_endpoint_rejects_invalid_github_url_before_cloning(tmp_path: Path) -> None:
    client, _, cloner, _, indexer, _ = _api(tmp_path)

    with client:
        response = client.post(
            "/api/v1/index", json={"github_url": "http://github.com/octo/repo"}
        )

    assert response.status_code == 422
    assert response.json()["code"] == "request_validation_error"
    assert "github_url" in response.json()["detail"]
    assert cloner.calls == []
    assert indexer.calls == []


def test_diagnose_endpoint_clones_and_indexes_github_repo_for_manual_log(
    tmp_path: Path,
) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    client, settings, _, runner, indexer, orchestrator = _api(tmp_path, cloner=cloner)
    allowed = tmp_path / "allowed"
    allowed.mkdir(exist_ok=True)

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "E   AssertionError: boom",
                "github_url": "https://github.com/octo/repo",
                "repo_path": str(allowed),
            },
        )

    assert response.status_code == 200
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert cloner.refs == [None]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]
    assert runner.calls == []
    request = orchestrator.calls[0]["request"]
    assert request.repo_path == str(cloned)
    assert request.raw_log == "E   AssertionError: boom"
    assert request.github_url == "https://github.com/octo/repo"
    assert settings.resolve_repo_path(request.repo_path) == cloned


def test_diagnose_endpoint_passes_github_ref_to_cloner(tmp_path: Path) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    client, _, _, _, indexer, orchestrator = _api(tmp_path, cloner=cloner)

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "E   AssertionError: boom",
                "github_url": "https://github.com/octo/repo",
                "github_ref": "feature/ast-chunking",
            },
        )

    assert response.status_code == 200
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert cloner.refs == ["feature/ast-chunking"]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]
    request = orchestrator.calls[0]["request"]
    assert request.github_ref == "feature/ast-chunking"


def test_diagnose_stream_emits_cloning_and_indexing_before_orchestrator_stages(
    tmp_path: Path,
) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    client, _, _, _, indexer, orchestrator = _api(tmp_path, cloner=cloner)

    with client:
        response = client.post(
            "/api/v1/diagnose/stream",
            json={
                "raw_log": "E   AssertionError: boom",
                "github_url": "https://github.com/octo/repo",
                "github_ref": "release/stream",
            },
            headers={"X-Request-ID": "req-stream-github"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-request-id"] == "req-stream-github"
    frames = []
    for block in response.text.replace("\r\n", "\n").split("\n\n"):
        data_lines = [
            line[5:].lstrip() for line in block.splitlines() if line.startswith("data:")
        ]
        if data_lines:
            frames.append(json.loads("\n".join(data_lines)))
    assert [frame["stage"] for frame in frames if frame["type"] == "stage"] == [
        "cloning",
        "indexing",
        "retrieving",
        "analyzing",
        "verifying",
        "reporting",
    ]
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert cloner.refs == ["release/stream"]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]
    request = orchestrator.calls[0]["request"]
    assert request.repo_path == str(cloned)
    assert request.github_url == "https://github.com/octo/repo"
    assert request.github_ref == "release/stream"
    assert frames[-1]["type"] == "result"
    assert frames[-1]["payload"]["request_id"] == "req-stream-github"


def test_index_endpoint_rejects_invalid_github_ref_before_cloning(tmp_path: Path) -> None:
    client, _, cloner, _, indexer, _ = _api(tmp_path)

    with client:
        response = client.post(
            "/api/v1/index",
            json={
                "github_url": "https://github.com/octo/repo",
                "github_ref": "main..evil",
            },
        )

    assert response.status_code == 422
    assert response.json()["code"] == "request_validation_error"
    assert "github_ref" in response.json()["detail"]
    assert cloner.calls == []
    assert indexer.calls == []


def test_diagnose_endpoint_auto_captures_failed_test_command(tmp_path: Path) -> None:
    repo = (tmp_path / "allowed" / "repo").resolve()
    repo.mkdir(parents=True)
    captured = CapturedFailure(
        command="pytest -q",
        exit_code=1,
        stdout="E   AssertionError: expected 1\n",
        stderr="short test summary\n",
        duration_seconds=0.03,
    )
    runner = RecordingCommandRunner(captured=captured)
    client, _, cloner, _, indexer, orchestrator = _api(tmp_path, command_runner=runner)

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "   ",
                "test_command": "pytest -q",
                "repo_path": str(repo),
            },
        )

    assert response.status_code == 200
    assert cloner.calls == []
    assert indexer.calls == []
    assert runner.calls == [(repo, "pytest -q")]
    request = orchestrator.calls[0]["request"]
    assert request.raw_log == "E   AssertionError: expected 1\n"
    assert request.log == "E   AssertionError: expected 1\n"
    assert request.stderr == "short test summary\n"
    assert request.test_command == "pytest -q"
    assert request.repo_path == str(repo)


def test_diagnose_endpoint_clones_then_auto_captures_in_managed_root(
    tmp_path: Path,
) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    captured = CapturedFailure(
        command="python -m pytest -q",
        exit_code=2,
        stdout="E   ModuleNotFoundError: No module named 'torch'\n",
        stderr="",
        duration_seconds=0.04,
    )
    runner = RecordingCommandRunner(captured=captured)
    client, settings, _, _, indexer, orchestrator = _api(
        tmp_path, cloner=cloner, command_runner=runner
    )

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "",
                "test_command": "python -m pytest -q",
                "github_url": "https://github.com/octo/repo.git",
            },
        )

    assert response.status_code == 200
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert indexer.calls == [{"repo_path": cloned, "include_runbooks": True}]
    assert runner.calls == [(cloned, "python -m pytest -q")]
    requested = orchestrator.calls[0]["request"]
    assert requested.repo_path == str(cloned)
    assert requested.raw_log == captured.stdout
    assert requested.stderr is None
    assert cloned.is_relative_to(settings.resolved_cloned_repos_dir())


def test_build_healthy_response_exposes_structured_passed_status() -> None:
    captured = CapturedFailure(
        command="pytest -q",
        exit_code=0,
        stdout="collected 12 items\n12 passed in 1.23s\n",
        stderr="",
        duration_seconds=0.42,
    )

    result = build_command_result(captured)
    response = build_healthy_response(
        captured,
        request_id="req-healthy-unit",
        repository="octo/repo",
    )

    assert result.status == "passed"
    assert result.exit_code == 0
    assert result.output_summary == "12 passed in 1.23s"
    assert response.status == "healthy"
    assert response.healthy is True
    assert response.repository == "octo/repo"
    assert response.command_result is not None
    assert response.command_result.status == "passed"
    assert response.command_result.exit_code == 0
    assert response.summary == "All checks passed — no errors found."
    assert response.latency_ms == pytest.approx(420.0)
    assert "12 passed in 1.23s" in (response.report_markdown or "")


def test_diagnose_endpoint_returns_healthy_for_passing_local_command(
    tmp_path: Path,
) -> None:
    repo = (tmp_path / "allowed" / "repo").resolve()
    repo.mkdir(parents=True)
    captured = CapturedFailure(
        command="pytest -q",
        exit_code=0,
        stdout="collected 12 items\n12 passed in 1.23s\n",
        stderr="",
        duration_seconds=0.42,
    )
    runner = RecordingCommandRunner(captured=captured)
    client, _, cloner, _, indexer, orchestrator = _api(tmp_path, command_runner=runner)

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "",
                "test_command": "pytest -q",
                "repo_path": str(repo),
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "healthy"
    assert payload["healthy"] is True
    assert payload["repository"] == "repo"
    assert payload["summary"] == "All checks passed — no errors found."
    assert payload["command_result"] == {
        "status": "passed",
        "command": "pytest -q",
        "exit_code": 0,
        "duration_seconds": pytest.approx(0.42),
        "output_summary": "12 passed in 1.23s",
        "stdout": "collected 12 items\n12 passed in 1.23s\n",
        "stderr": "",
    }
    assert payload["parsed_log"]["exit_code"] == 0
    assert payload["latency_ms"] == pytest.approx(420.0)
    assert cloner.calls == []
    assert indexer.calls == []
    assert runner.calls == [(repo, "pytest -q")]
    assert orchestrator.calls == []


def test_diagnose_endpoint_skips_indexing_and_llm_for_healthy_github_run(
    tmp_path: Path,
) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    cloner = RecordingCloner(target=cloned)
    captured = CapturedFailure(
        command="python -m pytest -q",
        exit_code=0,
        stdout="1 passed in 0.12s\n",
        stderr="",
        duration_seconds=0.12,
    )
    runner = RecordingCommandRunner(captured=captured)
    client, _, _, _, indexer, orchestrator = _api(
        tmp_path, cloner=cloner, command_runner=runner
    )

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "   ",
                "test_command": "python -m pytest -q",
                "github_url": "https://github.com/octo/repo.git",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "healthy"
    assert payload["repository"] == "octo/repo"
    assert payload["command_result"]["status"] == "passed"
    assert payload["command_result"]["exit_code"] == 0
    assert cloner.calls == ["https://github.com/octo/repo"]
    assert runner.calls == [(cloned, "python -m pytest -q")]
    assert indexer.calls == []
    assert orchestrator.calls == []


def test_diagnose_endpoint_requires_log_or_test_command(tmp_path: Path) -> None:
    client, _, cloner, runner, indexer, orchestrator = _api(tmp_path)

    with client:
        missing = client.post("/api/v1/diagnose", json={"raw_log": ""})
        blank_command = client.post(
            "/api/v1/diagnose",
            json={"raw_log": "   ", "test_command": "  "},
        )
        multiline = client.post(
            "/api/v1/diagnose",
            json={"raw_log": "", "test_command": "pytest -q\nrm -rf /"},
        )

    assert missing.status_code == 422
    assert missing.json()["code"] == "request_validation_error"
    assert "test_command" in missing.json()["detail"]
    assert blank_command.status_code == 422
    assert multiline.status_code == 422
    assert "single-line" in multiline.json()["detail"]
    assert cloner.calls == []
    assert runner.calls == []
    assert indexer.calls == []
    assert orchestrator.calls == []


def test_diagnose_endpoint_accepts_raw_log_and_rejects_conflicting_logs(
    tmp_path: Path,
) -> None:
    repo = (tmp_path / "allowed" / "repo").resolve()
    repo.mkdir(parents=True)
    client, _, _, runner, _, orchestrator = _api(tmp_path)

    with client:
        accepted = client.post(
            "/api/v1/diagnose",
            json={"raw_log": "ModuleNotFoundError: No module named 'torch'"},
        )
        conflict = client.post(
            "/api/v1/diagnose",
            json={"raw_log": "one", "log": "two", "repo_path": str(repo)},
        )
        legacy_with_empty_raw = client.post(
            "/api/v1/diagnose",
            json={"raw_log": "", "log": "legacy failure", "repo_path": str(repo)},
        )

    assert accepted.status_code == 200
    assert conflict.status_code == 422
    assert "only one" in conflict.json()["detail"]
    assert legacy_with_empty_raw.status_code == 200
    assert runner.calls == []
    assert orchestrator.calls[0]["request"].raw_log.startswith("ModuleNotFoundError")
    assert orchestrator.calls[1]["request"].raw_log == "legacy failure"


def test_diagnose_endpoint_maps_clone_and_test_command_errors(tmp_path: Path) -> None:
    cloned = (tmp_path / "clones" / "octo--repo").resolve()
    cloned.mkdir(parents=True)
    repo = (tmp_path / "allowed" / "repo").resolve()
    repo.mkdir(parents=True)

    clone_client, _, _, _, indexer, _ = _api(
        tmp_path,
        cloner=RecordingCloner(
            target=cloned,
            error=RepositoryCloneError("git clone failed with exit code 128"),
        ),
    )
    with clone_client:
        clone_response = clone_client.post(
            "/api/v1/index", json={"github_url": "https://github.com/octo/repo"}
        )

    runner_client, _, _, _, _, orchestrator = _api(
        tmp_path,
        command_runner=RecordingCommandRunner(
            error=CommandFailureError("test_command timed out after 120 seconds")
        ),
    )
    with runner_client:
        runner_response = runner_client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "",
                "test_command": "pytest -q",
                "repo_path": str(repo),
            },
        )

    assert clone_response.status_code == 422
    assert clone_response.json()["code"] == "github_clone_error"
    assert clone_response.json()["detail"] == "git clone failed with exit code 128"
    assert indexer.calls == []
    assert runner_response.status_code == 422
    assert runner_response.json()["code"] == "test_command_error"
    assert runner_response.json()["detail"] == "test_command timed out after 120 seconds"
    assert orchestrator.calls == []


def test_diagnose_endpoint_blocks_auto_capture_outside_allowed_roots(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    client, _, _, runner, _, orchestrator = _api(tmp_path)

    with client:
        response = client.post(
            "/api/v1/diagnose",
            json={
                "raw_log": "",
                "test_command": "pytest -q",
                "repo_path": str(outside),
            },
        )

    assert response.status_code == 403
    assert response.json()["code"] == "repository_access_denied"
    assert runner.calls == []
    assert orchestrator.calls == []


def test_managed_clone_root_is_automatically_allowed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    managed = tmp_path / "managed-clones"
    monkeypatch.setenv("TRACEPILOT_CLONED_REPOS_DIR", str(managed))
    monkeypatch.setenv("TRACEPILOT_GITHUB_CLONE_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("TRACEPILOT_TEST_COMMAND_TIMEOUT_SECONDS", "30")
    settings = Settings(_env_file=None, allowed_repo_roots=str(allowed))
    checkout = managed / "octo--repo"
    checkout.mkdir(parents=True)

    assert settings.cloned_repos_dir == managed
    assert settings.github_clone_timeout_seconds == 45
    assert settings.test_command_timeout_seconds == 30
    assert settings.resolved_cloned_repos_dir() in settings.allowed_root_paths()
    assert settings.resolve_repo_path(checkout) == checkout.resolve()
    with pytest.raises(RepositoryAccessError, match="outside"):
        settings.resolve_repo_path(tmp_path)
