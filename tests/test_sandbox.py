"""Phase 4 tests for Docker-isolated patch verification."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path
from typing import Any

import pytest

from app.agent import sandbox as sandbox_module
from app.agent.orchestrator import DiagnosisOrchestrator
from app.agent.sandbox import (
    PATCH_FILENAME,
    WORKSPACE_PATH,
    DockerSandboxVerifier,
)
from app.config import Settings
from app.errors import SandboxError
from app.schemas import SandboxStatus

SAMPLE_PATCH = (
    "diff --git a/app/model.py b/app/model.py\n"
    "--- a/app/model.py\n"
    "+++ b/app/model.py\n"
    "@@ -1 +1 @@\n"
    "-x = 1\n"
    "+x = 2\n"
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
        "sandbox_enabled": True,
        "sandbox_image": "tracepilot:latest",
        "sandbox_user": "tracepilot",
        "sandbox_timeout_seconds": 45,
        "sandbox_memory_limit": "512m",
        "sandbox_pids_limit": 64,
        "sandbox_nano_cpus": 500_000_000,
        "sandbox_network_disabled": True,
        "sandbox_max_output_chars": 2_000,
    }
    defaults.update(overrides)
    return Settings(**defaults)


class FakeExecResult:
    def __init__(self, exit_code: int = 0, output: bytes | str = b"") -> None:
        self.exit_code = exit_code
        self.output = output


class FakeContainer:
    def __init__(
        self,
        *,
        chown_result: FakeExecResult | None = None,
        apply_result: FakeExecResult | None = None,
        verify_result: FakeExecResult | None = None,
        start_error: Exception | None = None,
        put_error: Exception | None = None,
        remove_error: Exception | None = None,
    ) -> None:
        self.chown_result = chown_result or FakeExecResult(0, b"")
        self.apply_result = apply_result or FakeExecResult(0, b"")
        self.verify_result = verify_result or FakeExecResult(0, b"1 passed\n")
        self.start_error = start_error
        self.put_error = put_error
        self.remove_error = remove_error
        self.started = False
        self.put_calls: list[tuple[str, bytes]] = []
        self.exec_calls: list[dict[str, Any]] = []
        self.remove_calls: list[bool] = []

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    def put_archive(self, path: str, data: bytes) -> None:
        self.put_calls.append((path, bytes(data)))
        if self.put_error is not None:
            raise self.put_error

    def exec_run(self, cmd: Any, **kwargs: Any) -> tuple[int, bytes | str]:
        recorded = list(cmd) if isinstance(cmd, (list, tuple)) else cmd
        self.exec_calls.append({"cmd": recorded, **kwargs})
        if isinstance(recorded, list) and recorded and recorded[0] == "chown":
            result = self.chown_result
        elif isinstance(recorded, list) and recorded and recorded[0] == "git":
            result = self.apply_result
        elif isinstance(recorded, list) and recorded and recorded[0] == "timeout":
            result = self.verify_result
        else:
            raise AssertionError(f"Unexpected sandbox exec command: {recorded!r}")
        return result.exit_code, result.output

    def remove(self, force: bool = False) -> None:
        self.remove_calls.append(force)
        if self.remove_error is not None:
            raise self.remove_error


class FakeContainers:
    def __init__(
        self, container: FakeContainer, create_error: Exception | None = None
    ) -> None:
        self.container = container
        self.create_error = create_error
        self.create_calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> FakeContainer:
        self.create_calls.append(kwargs)
        if self.create_error is not None:
            raise self.create_error
        return self.container


class FakeDockerClient:
    def __init__(
        self, container: FakeContainer | None = None, create_error: Exception | None = None
    ) -> None:
        self.container = container or FakeContainer()
        self.containers = FakeContainers(self.container, create_error)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "app" / "model.py").write_text(
        "x = 1\n", encoding="utf-8", newline="\n"
    )
    (repo / "tests" / "test_model.py").write_text(
        "from app.model import x\n\ndef test_x():\n    assert x == 2\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "README.md").write_text(
        "# demo\n", encoding="utf-8", newline="\n"
    )
    (repo / ".tracepilot-verification.patch").write_text("stale host file\n", encoding="utf-8")

    excluded = {
        ".git/config": "secret repo config",
        ".venv/lib/site.py": "excluded venv",
        "__pycache__/model.pyc": "excluded bytecode",
        "node_modules/pkg/index.js": "excluded node module",
        "data/chroma/chroma.sqlite3": "excluded vector db",
        "app/.coverage": "excluded coverage",
    }
    for relative, content in excluded.items():
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return repo


def _tar_members(archive: bytes) -> dict[str, bytes | None]:
    members: dict[str, bytes | None] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        for member in tar.getmembers():
            extracted = tar.extractfile(member) if member.isfile() else None
            members[member.name] = extracted.read() if extracted is not None else None
    return members


def test_sandbox_success_builds_isolated_archive_runs_patch_and_verifies(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    container = FakeContainer(verify_result=FakeExecResult(0, b"1 passed in 0.02s\n"))
    client = FakeDockerClient(container)
    settings = _settings(tmp_path)

    result = DockerSandboxVerifier(settings, client=client).verify(
        repo_path=repo,
        patch=SAMPLE_PATCH,
        command="pytest -q tests/test_model.py",
    )

    assert result.status == SandboxStatus.PASSED
    assert result.ran is True
    assert result.patch_applied is True
    assert result.exit_code == 0
    assert result.container_exit_code is None
    assert result.timed_out is False
    assert result.reason is None
    assert result.command == "pytest -q tests/test_model.py"
    assert result.image == "tracepilot:latest"
    assert result.stdout == "1 passed in 0.02s"
    assert result.stderr == ""
    assert result.duration_seconds >= 0

    assert container.started is True
    assert container.remove_calls == [True]
    assert len(client.containers.create_calls) == 1
    create = client.containers.create_calls[0]
    assert create["image"] == "tracepilot:latest"
    assert create["working_dir"] == WORKSPACE_PATH
    assert create["user"] == "0:0"
    assert create["network_disabled"] is True
    assert create["mem_limit"] == "512m"
    assert create["pids_limit"] == 64
    assert create["nano_cpus"] == 500_000_000
    assert create["cap_drop"] == ["ALL"]
    assert create["cap_add"] == ["CHOWN"]
    assert create["security_opt"] == ["no-new-privileges:true"]
    assert create["init"] is True
    assert create["labels"] == {"tracepilot.sandbox": "verification"}
    assert create["command"][0] == "sh"
    assert "sleep" in " ".join(create["command"])

    assert len(container.put_calls) == 1
    archive_path, archive = container.put_calls[0]
    assert archive_path == "/"
    members = _tar_members(archive)
    assert members["workspace"] is None
    assert members["workspace/app"] is None
    assert members["workspace/tests"] is None
    assert members["workspace/app/model.py"] == b"x = 1\n"
    assert members["workspace/tests/test_model.py"].startswith(b"from app.model import x")
    assert members["workspace/README.md"] == b"# demo\n"
    assert members[f"workspace/{PATCH_FILENAME}"] == SAMPLE_PATCH.encode("utf-8")
    assert "workspace/.git/config" not in members
    assert "workspace/.venv/lib/site.py" not in members
    assert "workspace/__pycache__/model.pyc" not in members
    assert "workspace/node_modules/pkg/index.js" not in members
    assert "workspace/data/chroma/chroma.sqlite3" not in members
    assert "workspace/app/.coverage" not in members

    assert len(container.exec_calls) == 3
    chown_call, apply_call, verify_call = container.exec_calls
    assert chown_call == {
        "cmd": ["chown", "-R", "tracepilot", WORKSPACE_PATH],
        "user": "0:0",
        "demux": False,
    }
    assert apply_call["cmd"] == [
        "git",
        "apply",
        "--whitespace=nowarn",
        PATCH_FILENAME,
    ]
    assert apply_call["workdir"] == WORKSPACE_PATH
    assert apply_call["user"] == "tracepilot"
    assert verify_call["cmd"] == [
        "timeout",
        "-k",
        "5s",
        "45s",
        "sh",
        "-c",
        "pytest -q tests/test_model.py",
    ]
    assert verify_call["workdir"] == WORKSPACE_PATH
    assert verify_call["user"] == "tracepilot"


def test_sandbox_archive_skips_symlinks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "real.py").write_text("x = 1\n", encoding="utf-8")
    link = repo / "link.py"
    try:
        link.symlink_to(repo / "real.py")
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available on this platform")

    archive = sandbox_module.build_workspace_archive(repo, SAMPLE_PATCH)

    members = _tar_members(archive)
    assert "workspace/real.py" in members
    assert "workspace/link.py" not in members


def test_sandbox_reports_patch_apply_failure_without_running_command(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    container = FakeContainer(
        apply_result=FakeExecResult(1, b"error: patch failed: app/model.py:1\n")
    )
    client = FakeDockerClient(container)

    result = DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
        repo_path=repo,
        patch=SAMPLE_PATCH,
        command="pytest -q",
    )

    assert result.status == SandboxStatus.FAILED
    assert result.ran is False
    assert result.patch_applied is False
    assert result.exit_code is None
    assert result.timed_out is False
    assert "Patch did not apply cleanly: error: patch failed" in (result.reason or "")
    assert "error: patch failed" in result.stdout
    assert "pytest" not in result.stdout
    assert result.duration_seconds >= 0
    assert len(container.exec_calls) == 2
    assert container.exec_calls[1]["cmd"][0] == "git"
    assert container.remove_calls == [True]


def test_sandbox_reports_nonzero_verification_command(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    container = FakeContainer(
        verify_result=FakeExecResult(1, b"FAILED tests/test_model.py\n1 failed\n")
    )
    client = FakeDockerClient(container)

    result = DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
        repo_path=repo,
        patch=SAMPLE_PATCH,
        command="pytest -q",
    )

    assert result.status == SandboxStatus.FAILED
    assert result.ran is True
    assert result.patch_applied is True
    assert result.exit_code == 1
    assert result.timed_out is False
    assert result.reason == "Verification command exited with code 1."
    assert result.stdout == "FAILED tests/test_model.py\n1 failed"
    assert container.remove_calls == [True]


@pytest.mark.parametrize("exit_code", [124, 137])
def test_sandbox_reports_timeout(tmp_path: Path, exit_code: int) -> None:
    repo = _repo(tmp_path)
    container = FakeContainer(
        verify_result=FakeExecResult(exit_code, b"verification timed out\n")
    )
    client = FakeDockerClient(container)

    result = DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
        repo_path=repo,
        patch=SAMPLE_PATCH,
        command="pytest -q",
    )

    assert result.status == SandboxStatus.FAILED
    assert result.ran is True
    assert result.patch_applied is True
    assert result.exit_code == exit_code
    assert result.timed_out is True
    assert result.reason == "Verification command timed out after 45 seconds."
    assert container.remove_calls == [True]


def test_sandbox_truncates_output_and_strips_nul_bytes(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    output = b"prefix\x00" + (b"x" * 2_000) + b"TAIL"
    container = FakeContainer(verify_result=FakeExecResult(0, output))
    client = FakeDockerClient(container)
    settings = _settings(tmp_path, sandbox_max_output_chars=500)

    result = DockerSandboxVerifier(settings, client=client).verify(
        repo_path=repo,
        patch=SAMPLE_PATCH,
        command="pytest -q",
    )

    assert result.status == SandboxStatus.PASSED
    assert len(result.stdout) <= 500
    assert "... [output truncated] ..." in result.stdout
    assert result.stdout.endswith("TAIL")
    assert "\x00" not in result.stdout


def test_sandbox_rejects_multiline_command_and_invalid_user(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    client = FakeDockerClient()

    with pytest.raises(SandboxError, match="single line"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q\nwhoami"
        )
    with pytest.raises(SandboxError, match="non-empty command"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="   "
        )
    with pytest.raises(SandboxError, match="non-empty patch"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=repo, patch=" ", command="pytest -q"
        )
    with pytest.raises(SandboxError, match="TRACEPILOT_SANDBOX_USER"):
        DockerSandboxVerifier(
            _settings(tmp_path, sandbox_user="bad user;rm -rf /"), client=client
        ).verify(repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q")

    assert client.containers.create_calls == []


def test_sandbox_requires_enabled_setting_and_valid_repo(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    client = FakeDockerClient()

    with pytest.raises(SandboxError, match="disabled"):
        DockerSandboxVerifier(
            _settings(tmp_path, sandbox_enabled=False), client=client
        ).verify(repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q")
    with pytest.raises(SandboxError, match="not accessible"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=tmp_path / "missing", patch=SAMPLE_PATCH, command="pytest -q"
        )
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(SandboxError, match="must be a directory"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=file_path, patch=SAMPLE_PATCH, command="pytest -q"
        )
    assert client.containers.create_calls == []


def test_sandbox_archive_limits_are_enforced_without_starting_docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    client = FakeDockerClient()

    monkeypatch.setattr(sandbox_module, "MAX_ARCHIVE_FILES", 2)
    with pytest.raises(SandboxError, match="too many files"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q"
        )

    monkeypatch.setattr(sandbox_module, "MAX_ARCHIVE_FILES", 10_000)
    monkeypatch.setattr(sandbox_module, "MAX_SINGLE_FILE_BYTES", 3)
    with pytest.raises(SandboxError, match="file is too large"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q"
        )

    small_repo = tmp_path / "small"
    small_repo.mkdir()
    (small_repo / "a.txt").write_text("12345", encoding="utf-8")
    (small_repo / "b.txt").write_text("12345", encoding="utf-8")
    monkeypatch.setattr(sandbox_module, "MAX_SINGLE_FILE_BYTES", 1_000)
    monkeypatch.setattr(sandbox_module, "MAX_ARCHIVE_BYTES", 8)
    with pytest.raises(SandboxError, match="Repository is too large"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=small_repo, patch="small", command="pytest -q"
        )
    assert client.containers.create_calls == []

    empty_repo = tmp_path / "empty"
    empty_repo.mkdir()
    monkeypatch.setattr(sandbox_module, "MAX_ARCHIVE_BYTES", 5)
    with pytest.raises(SandboxError, match="Repository and patch are too large"):
        DockerSandboxVerifier(_settings(tmp_path), client=client).verify(
            repo_path=empty_repo,
            patch="diff --git a/a b/a\n",
            command="pytest -q",
        )
    assert client.containers.create_calls == []


def test_sandbox_maps_container_lifecycle_errors_and_cleans_up(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    create_failure = FakeDockerClient(
        create_error=RuntimeError("No such image: tracepilot:latest")
    )
    with pytest.raises(SandboxError, match="Unable to create sandbox container"):
        DockerSandboxVerifier(_settings(tmp_path), client=create_failure).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q"
        )
    assert create_failure.container.remove_calls == []

    put_failure_container = FakeContainer(put_error=RuntimeError("extraction failed"))
    put_failure = FakeDockerClient(put_failure_container)
    with pytest.raises(
        SandboxError,
        match="Docker sandbox verification failed: RuntimeError: extraction failed",
    ):
        DockerSandboxVerifier(_settings(tmp_path), client=put_failure).verify(
            repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q"
        )
    assert put_failure_container.remove_calls == [True]

    chown_container = FakeContainer(
        chown_result=FakeExecResult(1, b"chown: invalid user: 'tracepilot'\n")
    )
    with pytest.raises(
        SandboxError,
        match="Unable to prepare sandbox workspace permissions: chown: invalid user",
    ):
        DockerSandboxVerifier(
            _settings(tmp_path), client=FakeDockerClient(chown_container)
        ).verify(repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q")
    assert chown_container.remove_calls == [True]

    cleanup_failure = FakeContainer(remove_error=RuntimeError("cleanup failed"))
    result = DockerSandboxVerifier(
        _settings(tmp_path), client=FakeDockerClient(cleanup_failure)
    ).verify(repo_path=repo, patch=SAMPLE_PATCH, command="pytest -q")
    assert result.status == SandboxStatus.PASSED
    assert cleanup_failure.remove_calls == [True]


def test_orchestrator_lazily_wires_docker_verifier_only_when_enabled(
    tmp_path: Path,
) -> None:
    disabled = DiagnosisOrchestrator(_settings(tmp_path, sandbox_enabled=False), llm=object())
    assert disabled._get_verifier() is None

    enabled = DiagnosisOrchestrator(_settings(tmp_path, sandbox_enabled=True), llm=object())
    verifier = enabled._get_verifier()
    assert isinstance(verifier, DockerSandboxVerifier)
    assert enabled._get_verifier() is verifier


@pytest.mark.integration
def test_real_docker_sandbox_verifies_patch(tmp_path: Path) -> None:
    if os.getenv("TRACEPILOT_RUN_INTEGRATION") != "1":
        pytest.skip("Set TRACEPILOT_RUN_INTEGRATION=1 to run the real Docker sandbox test")
    docker = pytest.importorskip("docker")
    try:
        client = docker.from_env()
        client.ping()
    except Exception as exc:
        pytest.skip(f"Docker daemon unavailable: {exc}")

    image = os.getenv("TRACEPILOT_SANDBOX_IMAGE", "tracepilot:latest")
    try:
        client.images.get(image)
    except Exception as exc:
        pytest.skip(f"Sandbox image {image!r} is not available: {exc}")

    repo = tmp_path / "calc"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    patch = (
        "diff --git a/calc.py b/calc.py\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a - b\n"
        "+    return a + b\n"
    )
    settings = _settings(tmp_path, sandbox_image=image, sandbox_timeout_seconds=90)
    result = DockerSandboxVerifier(settings).verify(
        repo_path=repo, patch=patch, command="python -m pytest -q test_calc.py"
    )
    assert result.status == SandboxStatus.PASSED
    assert result.patch_applied is True
    assert result.exit_code == 0
