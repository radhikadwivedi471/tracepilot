"""Environment-driven configuration for TracePilot."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.errors import RepositoryAccessError


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and an optional `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="TRACEPILOT_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "TracePilot"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"

    # LLM: provider-agnostic OpenAI-compatible client settings.
    llm_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "TRACEPILOT_LLM_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY"
        ),
    )
    llm_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "TRACEPILOT_LLM_BASE_URL", "LLM_BASE_URL", "OPENAI_BASE_URL"
        ),
    )
    llm_model: str = Field(
        default="gpt-4o-mini",
        validation_alias=AliasChoices(
            "TRACEPILOT_LLM_MODEL", "LLM_MODEL", "OPENAI_MODEL"
        ),
    )
    llm_timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_max_output_tokens: int = Field(default=3000, ge=256, le=32000)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    llm_json_mode: bool = True

    # Hybrid RAG.
    chroma_dir: Path = Path("./data/chroma")
    chroma_code_collection: str = "tracepilot_code"
    chroma_runbook_collection: str = "tracepilot_runbooks"
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_device: str = "cpu"
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    runbooks_dir: Path = Path("./runbooks")
    max_index_file_bytes: int = Field(default=512_000, ge=1_024, le=10_000_000)
    chunk_size_lines: int = Field(default=40, ge=5, le=400)
    chunk_overlap_lines: int = Field(default=10, ge=0, le=200)

    # Repository access control and managed clones.
    allowed_repo_roots: str = "."
    cloned_repos_dir: Path = Path("./data/cloned_repos")
    github_clone_timeout_seconds: float = Field(default=120.0, ge=1.0, le=600.0)

    # Local test-command auto-capture.
    test_command_timeout_seconds: float = Field(default=120.0, ge=0.1, le=1800.0)

    # Log handling.
    max_log_chars: int = Field(default=200_000, ge=1_000, le=2_000_000)
    stderr_tail_lines: int = Field(default=50, ge=5, le=200)

    # API and retrieval defaults.
    api_auth_token: SecretStr | None = None
    code_top_k: int = Field(default=5, ge=0, le=20)
    runbook_top_k: int = Field(default=2, ge=0, le=10)
    candidate_pool_size: int = Field(default=20, ge=5, le=100)
    rrf_k: int = Field(default=60, ge=1, le=1000)

    # GitHub reporting.
    github_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("TRACEPILOT_GITHUB_TOKEN", "GITHUB_TOKEN"),
    )
    github_api_url: str = Field(
        default="https://api.github.com",
        validation_alias=AliasChoices(
            "TRACEPILOT_GITHUB_API_URL", "GITHUB_API_URL"
        ),
    )
    github_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)

    # Optional Docker sandbox verification.
    sandbox_enabled: bool = False
    sandbox_image: str = "tracepilot:latest"
    sandbox_user: str = "tracepilot"
    sandbox_timeout_seconds: int = Field(default=120, ge=5, le=1800)
    sandbox_memory_limit: str = "1g"
    sandbox_pids_limit: int = Field(default=128, ge=16, le=4096)
    sandbox_nano_cpus: int = Field(default=1_000_000_000, ge=100_000_000)
    sandbox_network_disabled: bool = True
    sandbox_max_output_chars: int = Field(default=12_000, ge=500, le=100_000)

    @field_validator("chunk_overlap_lines")
    @classmethod
    def _overlap_must_be_smaller_than_chunk_size(cls, value: int) -> int:
        if value > 400:
            raise ValueError("chunk_overlap_lines must be <= 400")
        return value

    @field_validator("llm_model", "embedding_model", "sandbox_image", "chroma_code_collection")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be empty")
        return value.strip()

    def model_post_init(self, __context: object) -> None:
        if self.chunk_overlap_lines >= self.chunk_size_lines:
            raise ValueError("chunk_overlap_lines must be smaller than chunk_size_lines")

    @property
    def llm_configured(self) -> bool:
        """Whether an API key is available for live LLM calls."""
        return bool(self.llm_api_key and self.llm_api_key.get_secret_value().strip())

    @property
    def api_auth_enabled(self) -> bool:
        return bool(self.api_auth_token and self.api_auth_token.get_secret_value().strip())

    @property
    def github_configured(self) -> bool:
        token = self.github_token.get_secret_value() if self.github_token else ""
        return bool(token.strip())

    def allowed_root_paths(self) -> list[Path]:
        """Return configured repository roots as resolved absolute paths."""
        raw_roots = [item.strip() for item in self.allowed_repo_roots.split(",") if item.strip()]
        if not raw_roots:
            raw_roots = ["."]
        resolved: list[Path] = []
        for raw in raw_roots:
            candidate = Path(raw).expanduser()
            if not candidate.is_absolute():
                candidate = Path.cwd() / candidate
            resolved.append(candidate.resolve(strict=False))
        managed_clones = self.resolved_cloned_repos_dir()
        if managed_clones not in resolved:
            resolved.append(managed_clones)
        return resolved

    def resolve_repo_path(self, repo_path: str | Path) -> Path:
        """Resolve and authorize a repository path against configured roots."""
        raw_path = str(repo_path).strip()
        if not raw_path:
            raise RepositoryAccessError("Repository path must not be empty")
        if "\x00" in raw_path:
            raise RepositoryAccessError("Repository path contains an invalid character")

        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        try:
            resolved = candidate.resolve(strict=True)
        except OSError as exc:
            raise RepositoryAccessError(f"Repository path does not exist: {raw_path}") from exc

        if not resolved.is_dir():
            raise RepositoryAccessError("Repository path must be a directory")

        roots = self.allowed_root_paths()
        if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
            raise RepositoryAccessError(
                "Repository path is outside the configured allowed repository roots"
            )
        return resolved

    def resolved_chroma_dir(self) -> Path:
        path = self.chroma_dir.expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()

    def resolved_cloned_repos_dir(self) -> Path:
        path = self.cloned_repos_dir.expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()

    def resolved_runbooks_dir(self) -> Path:
        path = self.runbooks_dir.expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
