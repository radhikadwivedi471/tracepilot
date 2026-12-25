"""Tests for deterministic log sanitization and failure signal extraction."""

from __future__ import annotations

import pytest

from app.ingestion.log_parser import LogParser
from app.schemas import FailureCategory, ParsedLog


@pytest.fixture
def parser() -> LogParser:
    return LogParser(max_chars=20_000, stderr_tail_lines=50)


def test_strips_ansi_osc_and_control_sequences(parser: LogParser) -> None:
    raw = (
        "\x1b[31;1mERROR\x1b[0m failed to load model\r\n"
        "See \x1b]8;;https://example.com/docs\x1b\\the docs\x1b]8;;\x1b\\\n"
        "\x1b[2K\x1b[1Gprogress 100%\x00\n"
    )

    parsed = parser.parse(raw)

    assert isinstance(parsed, ParsedLog)
    assert "\x1b" not in parsed.sanitized_log
    assert "\x00" not in parsed.sanitized_log
    assert "\r" not in parsed.sanitized_log
    assert "ERROR failed to load model" in parsed.sanitized_log
    assert "See the docs" in parsed.sanitized_log
    assert "progress 100%" in parsed.sanitized_log


def test_redacts_common_secret_formats(parser: LogParser) -> None:
    secrets = [
        "abcdefghijklmnopqrstuvwxyz123",
        "supersecretvalue123",
        "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        "sk-proj-abcdefghijklmnopqrstuvwxyz",
        "password123",
        "AKIAIOSFODNN7EXAMPLE",
    ]
    raw = "\n".join(
        [
            f"Authorization: Bearer {secrets[0]}",
            f"api_key={secrets[1]}",
            f"GITHUB_TOKEN={secrets[2]}",
            f"OPENAI_API_KEY={secrets[3]}",
            f"git clone https://user:{secrets[4]}@github.com/acme/repo.git",
            f"AWS_ACCESS_KEY_ID={secrets[5]}",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
        ]
    )

    parsed = parser.parse(raw)

    assert parsed.secrets_redacted >= 6
    for secret in secrets:
        assert secret not in parsed.sanitized_log
    assert "[REDACTED]" in parsed.sanitized_log
    assert "[REDACTED_GITHUB_TOKEN]" in parsed.sanitized_log
    assert "[REDACTED_PRIVATE_KEY]" in parsed.sanitized_log


def test_extracts_traceback_frames_exceptions_files_and_exit_code(parser: LogParser) -> None:
    raw = (
        "Traceback (most recent call last):\n"
        '  File "/workspace/train.py", line 41, in <module>\n'
        "    run()\n"
        '  File "/workspace/model.py", line 17, in forward\n'
        "    return self.linear(x)\n"
        "RuntimeError: mat1 and mat2 shapes cannot be multiplied (32x128 and 64x10)\n"
        "##[error]Process completed with exit code 1.\n"
    )

    parsed = parser.parse(raw)

    assert parsed.exit_code == 1
    assert parsed.exceptions == [
        "RuntimeError: mat1 and mat2 shapes cannot be multiplied (32x128 and 64x10)"
    ]
    assert [(frame.file, frame.line, frame.function) for frame in parsed.stack_frames] == [
        ("/workspace/train.py", 41, "<module>"),
        ("/workspace/model.py", 17, "forward"),
    ]
    assert parsed.stack_frames[0].code == "run()"
    assert parsed.stack_frames[1].code == "return self.linear(x)"
    assert "/workspace/train.py" in parsed.referenced_files
    assert "/workspace/model.py" in parsed.referenced_files
    assert parsed.shape_mismatch_details
    assert parsed.category_hints[0] == FailureCategory.TENSOR_SHAPE_MISMATCH


def test_extracts_pytest_assertion_failure_and_frames(parser: LogParser) -> None:
    raw = (
        "tests/test_model.py:12: in test_accuracy\n"
        "    assert score == pytest.approx(0.5)\n"
        "E   AssertionError: assert 0.25 == 0.5\n"
        "=========================== short test summary info ============================\n"
        "FAILED tests/test_model.py::test_accuracy - AssertionError: assert 0.25 == 0.5\n"
        "1 failed, 4 passed in 0.42s\n"
    )

    parsed = parser.parse(raw)

    assert "AssertionError: assert 0.25 == 0.5" in parsed.exceptions
    assert parsed.stack_frames[0].file == "tests/test_model.py"
    assert parsed.stack_frames[0].line == 12
    assert parsed.stack_frames[0].function == "test_accuracy"
    assert FailureCategory.TEST_ASSERTION in parsed.category_hints
    assert any("1 failed" in line for line in parsed.error_lines)


def test_extracts_cuda_oom_and_exit_code_137(parser: LogParser) -> None:
    raw = (
        "torch.cuda.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB.\n"
        "GPU 0 has a total capacity of 15.77 GiB of which 512.00 MiB is free.\n"
        "Process 1234 terminated with exit code 137\n"
    )

    parsed = parser.parse(raw)

    assert parsed.exit_code == 137
    assert any("OutOfMemoryError" in item for item in parsed.exceptions)
    assert len(parsed.cuda_oom_details) >= 2
    assert parsed.category_hints[0] == FailureCategory.CUDA_OOM


def test_extracts_missing_module_and_dependency_hint(parser: LogParser) -> None:
    raw = (
        "Traceback (most recent call last):\n"
        '  File "/workspace/train.py", line 3, in <module>\n'
        "    import torchvision\n"
        "ModuleNotFoundError: No module named 'torchvision'\n"
    )

    parsed = parser.parse(raw)

    assert parsed.missing_modules == ["torchvision"]
    assert FailureCategory.DEPENDENCY in parsed.category_hints
    assert parsed.stack_frames[0].function == "<module>"


def test_extracts_missing_environment_variables_from_multiple_formats(parser: LogParser) -> None:
    raw = "\n".join(
        [
            "KeyError: 'DATABASE_URL'",
            "ValueError: Missing required environment variable: WANDB_API_KEY",
            'The "REDIS_URL" variable is not set. Defaulting to a blank string.',
            "OPENAI_API_KEY is not set",
        ]
    )

    parsed = parser.parse(raw)

    assert {"DATABASE_URL", "WANDB_API_KEY", "REDIS_URL", "OPENAI_API_KEY"}.issubset(
        parsed.missing_env_vars
    )
    assert FailureCategory.CONFIG_ENV in parsed.category_hints


def test_detects_linux_permission_and_path_errors(parser: LogParser) -> None:
    raw = (
        "PermissionError: [Errno 13] Permission denied: '/mnt/data/train.csv'\n"
        "bash: ./run.sh: Permission denied\n"
        "cp: cannot create regular file '/opt/app/model.pt': Read-only file system\n"
        "cat: /workspace/missing.yaml: No such file or directory\n"
    )

    parsed = parser.parse(raw)

    assert FailureCategory.LINUX_PERMISSION_PATH in parsed.category_hints
    assert any("train.csv" in line for line in parsed.error_lines)
    assert "/workspace/missing.yaml" in parsed.referenced_files


def test_stderr_tail_uses_last_50_lines_of_separate_stderr(parser: LogParser) -> None:
    raw_log = "stdout line 1\nstdout line 2\n"
    stderr = "\n".join(f"stderr line {index}" for index in range(1, 81))

    parsed = parser.parse(raw_log, stderr=stderr)

    tail_lines = parsed.stderr_tail.splitlines()
    assert len(tail_lines) == 50
    assert tail_lines[0] == "stderr line 31"
    assert tail_lines[-1] == "stderr line 80"
    assert "stderr line 30" not in parsed.stderr_tail
    assert "stdout line 1" in parsed.sanitized_log


def test_stderr_tail_falls_back_to_log_tail(parser: LogParser) -> None:
    raw = "\n".join(f"line {index}" for index in range(1, 61))

    parsed = parser.parse(raw)

    tail_lines = parsed.stderr_tail.splitlines()
    assert len(tail_lines) == 50
    assert tail_lines[0] == "line 11"
    assert tail_lines[-1] == "line 60"


def test_truncates_large_logs_in_the_middle_but_preserves_tail() -> None:
    parser = LogParser(max_chars=1_000, stderr_tail_lines=50)
    raw = "HEAD_MARKER\n" + ("noise " * 2_000) + "\nTAIL_MARKER\nexit code 1\n"

    parsed = parser.parse(raw)

    assert parsed.was_truncated is True
    assert len(parsed.sanitized_log) <= 1_000
    assert parsed.sanitized_chars == len(parsed.sanitized_log)
    assert parsed.raw_chars == len(raw)
    assert parsed.sanitized_log.startswith("HEAD_MARKER")
    assert "truncated the middle" in parsed.sanitized_log
    assert "TAIL_MARKER" in parsed.sanitized_log
    assert parsed.exit_code == 1


def test_exit_code_uses_last_reported_status(parser: LogParser) -> None:
    raw = "\n".join(
        [
            "Command exited with code 0",
            "pytest: command exited with exit code 2",
            "subprocess.CalledProcessError: Command 'pytest' returned non-zero exit status 2.",
        ]
    )

    parsed = parser.parse(raw)

    assert parsed.exit_code == 2


def test_handles_empty_and_binary_like_input(parser: LogParser) -> None:
    empty = parser.parse("")
    assert empty.raw_chars == 0
    assert empty.sanitized_log == ""
    assert empty.stderr_tail == ""
    assert empty.exit_code is None
    assert empty.exceptions == []
    assert empty.category_hints == [FailureCategory.UNKNOWN]

    binary = parser.parse("\x01\x02\x1b[31mboom\x1b[0m\x7f")
    assert binary.sanitized_log == "boom"


def test_parse_is_deterministic(parser: LogParser) -> None:
    raw = "RuntimeError: The size of tensor a (3) must match the size of tensor b (4)\nexit code 1\n"

    first = parser.parse(raw)
    second = parser.parse(raw)

    assert first.model_dump() == second.model_dump()


def test_sanitized_log_is_excluded_from_serialized_output(parser: LogParser) -> None:
    parsed = parser.parse("secret-ish content\n" + "x" * 100)

    dumped = parsed.model_dump()

    assert "sanitized_log" not in dumped
    assert parsed.sanitized_log
