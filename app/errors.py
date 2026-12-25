"""Domain exceptions shared across TracePilot layers."""


class TracePilotError(Exception):
    """Base class for expected, user-facing TracePilot failures."""

    code = "tracepilot_error"
    status_code = 500

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


class ConfigurationError(TracePilotError):
    code = "configuration_error"
    status_code = 503


class RepositoryAccessError(TracePilotError):
    code = "repository_access_denied"
    status_code = 403


class RepositoryIndexError(TracePilotError):
    code = "repository_index_error"
    status_code = 422


class RepositoryCloneError(TracePilotError):
    code = "github_clone_error"
    status_code = 422


class TestCommandError(TracePilotError):
    code = "test_command_error"
    status_code = 422


class RetrievalError(TracePilotError):
    code = "retrieval_error"
    status_code = 503


class LLMError(TracePilotError):
    code = "llm_error"
    status_code = 502


class LLMResponseError(LLMError):
    code = "llm_invalid_response"
    status_code = 502


class PatchValidationError(TracePilotError):
    code = "invalid_patch"
    status_code = 422


class SandboxError(TracePilotError):
    code = "sandbox_error"
    status_code = 500


class GitHubReportingError(TracePilotError):
    code = "github_reporting_error"
    status_code = 502
