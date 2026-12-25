"""Configuration and repository access boundary tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.errors import RepositoryAccessError


def _settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": None,
        "llm_base_url": None,
        "github_token": None,
        "api_auth_token": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_llm_and_github_aliases_are_supported() -> None:
    settings = _settings(
        llm_api_key="test-key",
        llm_base_url="https://example.invalid/v1",
        github_token="test-token",
    )

    assert settings.llm_configured is True
    assert settings.llm_base_url == "https://example.invalid/v1"
    assert settings.github_configured is True
    assert "test-key" not in repr(settings)


def test_environment_prefix_and_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "from-alias")
    monkeypatch.setenv("TRACEPILOT_LLM_MODEL", "from-prefix")
    monkeypatch.setenv("TRACEPILOT_MAX_LOG_CHARS", "150000")
    monkeypatch.setenv("TRACEPILOT_ALLOWED_REPO_ROOTS", ".")

    settings = Settings(_env_file=None)

    assert settings.llm_configured is True
    assert settings.llm_model == "from-prefix"
    assert settings.max_log_chars == 150_000


def test_repo_path_must_exist_be_directory_and_respect_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    repo = allowed / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    file_path = allowed / "file.txt"
    file_path.write_text("x", encoding="utf-8")

    settings = _settings(allowed_repo_roots=str(allowed))

    assert settings.resolve_repo_path(repo) == repo.resolve()
    with pytest.raises(RepositoryAccessError, match="outside"):
        settings.resolve_repo_path(outside)
    with pytest.raises(RepositoryAccessError, match="must be a directory"):
        settings.resolve_repo_path(file_path)
    with pytest.raises(RepositoryAccessError, match="does not exist"):
        settings.resolve_repo_path(allowed / "missing")
    with pytest.raises(RepositoryAccessError, match="empty"):
        settings.resolve_repo_path("  ")


def test_repo_path_cannot_escape_root_via_symlink(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = allowed / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks are not available on this platform")

    settings = _settings(allowed_repo_roots=str(allowed))

    with pytest.raises(RepositoryAccessError, match="outside"):
        settings.resolve_repo_path(link)


def test_invalid_chunk_configuration_is_rejected() -> None:
    with pytest.raises(ValueError, match="chunk_overlap_lines"):
        _settings(chunk_size_lines=20, chunk_overlap_lines=20)
