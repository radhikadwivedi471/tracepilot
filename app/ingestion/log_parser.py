"""Sanitize and extract deterministic failure signals from raw execution logs."""

from __future__ import annotations

import re

from app.schemas import FailureCategory, ParsedLog, StackFrame

_ANSI_ESCAPE_RE = re.compile(
    r"""
    \x1B
    (?:
        \[[0-?]*[ -/]*[@-~]
      | \][^\x07\x1B]*(?:\x07|\x1B\\)
      | P[^\x1B]*\x1B\\
      | [@-Z\\-_]
    )
    | \x9B[0-?]*[ -/]*[@-~]
    """,
    re.VERBOSE,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    (re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(Basic)\s+[A-Za-z0-9+/=]{12,}"), r"\1 [REDACTED]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|passwd|"
            r"private[_-]?key|access[_-]?key)(\s*[:=]\s*)(['\"]?)([^\s'\",;&]{6,})\3"
        ),
        r"\1\2\3[REDACTED]\3",
    ),
    (re.compile(r"(?i)(https?://)([^/\s:@]+):([^/\s@]+)@"), r"\1[REDACTED]@"),
]

_EXIT_CODE_PATTERNS = [
    re.compile(
        r"(?i)\b(?:process completed with exit code|exited with (?:exit )?(?:code|status)|"
        r"exit code|exit status|returncode|return code)\s*[:=]?\s*(-?\d+)\b"
    ),
    re.compile(r"(?i)\breturned non-zero exit status\s+(-?\d+)\b"),
    re.compile(
        r"(?i)\b(?:shell|command|script|container) (?:exited|terminated) "
        r"with (?:exit )?(?:code|status)\s+(-?\d+)"
    ),
]

_EXCEPTION_LINE_RE = re.compile(
    r"^\s*(?:E\s+|\[error\]\s*)?"
    r"((?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Exit|Failure|Interrupt))"
    r"(?::\s*(.*))?$"
)

_PYTHON_FRAME_RE = re.compile(
    r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<function>.+))?\s*$'
)
_PYTEST_FRAME_RE = re.compile(
    r"^(?P<file>[^\s:]+\.py):(?P<line>\d+): in (?P<function>[\w.<>]+)\s*$"
)
_SHELL_FRAME_RE = re.compile(
    r"^(?P<file>[^\s:]+\.(?:sh|bash)): line (?P<line>\d+): (?P<code>.+)$"
)

_FILE_REFERENCE_RE = re.compile(
    r"(?<![:\w./-])"
    r"((?:[A-Za-z]:)?(?:/|\.{1,2}/)?(?:[\w.-]+/)*[\w.-]+"
    r"\.(?:py|pyi|ya?ml|toml|json|jsonl|cfg|ini|sh|bash|txt|md))"
    r"(?=[:,\s'\"\)\]\(]|$)",
    re.IGNORECASE,
)
_DOCKERFILE_RE = re.compile(r"(?<![\w.-])Dockerfile(?![\w.-])")

_ERROR_LINE_RE = re.compile(
    r"(?i)\b(?:error|exception|fatal|failed|failure|traceback|assertionerror|"
    r"cuda out of memory|outofmemoryerror|oomkilled|killed|permission denied|"
    r"operation not permitted|read-only file system|no such file or directory|"
    r"modulenotfounderror|importerror|keyerror|econnrefused|timed out|"
    r"could not find a version that satisfies|no matching distribution found|"
    r"resolutionimpossible|unsatisfiable)\b"
)

_CUDA_OOM_RE = re.compile(
    r"(?i)(?:torch(?:\.cuda)?\.OutOfMemoryError|CUDA out of memory|"
    r"CUDA error: out of memory|CUBLAS_STATUS_ALLOC_FAILED|OOMKilled|"
    r"Killed process \d+ .*out of memory|OutOfMemoryError)"
)
_OOM_DETAIL_RE = re.compile(
    r"(?i)(?:tried to allocate|GPU \d+ has a total capacity|"
    r"memory in use|OutOfMemoryError|CUDA out of memory|OOMKilled|"
    r"out of memory|memory limit|allocat\w* failed)"
)

_SHAPE_MISMATCH_RE = re.compile(
    r"(?i)(?:mat1 and mat2 shapes cannot be multiplied|"
    r"shapes? (?:are )?not (?:aligned|broadcastable)|size mismatch|"
    r"shape .{0,40}mismatch|"
    r"The size of tensor a .* must match the size of tensor b|"
    r"must match the (?:existing|target) size|"
    r"tensors? must have (?:the )?same (?:number of )?dimensions|"
    r"shape .{0,80}is invalid for input of size|"
    r"Expected (?:input )?batch_size .* to match|"
    r"Expected \d+D input \(got \d+D input\)|"
    r"view size is not compatible with input tensor|"
    r"dimension out of range|index \d+ is out of bounds for dimension|"
    r"grad(?:ient)? shape .{0,40}mismatch|"
    r"not enough values to unpack|too many values to unpack)"
)

_MISSING_MODULE_RE = re.compile(
    r"(?i)(?:ModuleNotFoundError|ImportError):\s*No module named\s+['\"]?([A-Za-z_][\w.]*)"
)

_MISSING_ENV_PATTERNS = [
    re.compile(
        r"(?i)\b(?:missing(?: required)?|required)\s+"
        r"(?:environment variable|env var|env variable|setting|"
        r"config(?:uration)?(?: value| key)?)\s*[:=\-]?\s*[`'\"]?([A-Z][A-Z0-9_]{2,})"
    ),
    re.compile(
        r"(?i)\b(?:environment variable|env var|env variable)\s+[`'\"]?"
        r"([A-Z][A-Z0-9_]{2,})[`'\"]?\s+(?:is not set|is missing|must be set|"
        r"not set|is required)"
    ),
    re.compile(
        r"(?i)\bthe\s+[`'\"]?([A-Z][A-Z0-9_]{2,})[`'\"]?\s+variable is not set"
    ),
    re.compile(
        r"(?i)\b([A-Z][A-Z0-9_]{2,})\s+(?:environment variable is not set|"
        r"env var is not set|is not set)"
    ),
    re.compile(r"(?i)\bKeyError:\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
]

_PERMISSION_RE = re.compile(
    r"(?i)(?:Permission denied|Operation not permitted|Read-only file system|"
    r"\bEACCES\b|\bEPERM\b|\bEROFS\b|PermissionError|"
    r"No such file or directory|FileNotFoundError)"
)
_TEST_FAILURE_RE = re.compile(
    r"(?i)(?:AssertionError|^FAILED\s+\S+|\b\d+ failed\b|short test summary info|"
    r"=+ FAILURES =+|pytest\.fail|\bassert\s+.+==)",
    re.MULTILINE,
)
_DEPENDENCY_RE = re.compile(
    r"(?i)(?:No module named|ModuleNotFoundError|Could not find a version that satisfies|"
    r"No matching distribution found|ResolutionImpossible|UnsatisfiableError|"
    r"dependency.{0,30}conflict|ImportError|npm ERR! code ERESOLVE|"
    r"Cannot find module|Cannot find package)"
)

_MAX_ANALYSIS_LINE_CHARS = 2_000
_STDERR_TAIL_MAX_CHARS = 120_000
_TRUNCATION_MARKER = "\n... [TracePilot truncated the middle of this log] ...\n"


class LogParser:
    """Deterministic, LLM-free log sanitizer and failure signal extractor."""

    def __init__(self, *, max_chars: int = 200_000, stderr_tail_lines: int = 50) -> None:
        if max_chars < 1_000:
            raise ValueError("max_chars must be at least 1000")
        if stderr_tail_lines < 1:
            raise ValueError("stderr_tail_lines must be positive")
        self.max_chars = max_chars
        self.stderr_tail_lines = stderr_tail_lines

    def parse(self, raw_log: str, stderr: str | None = None) -> ParsedLog:
        """Sanitize a log and extract stack traces, exit codes, and failure hints."""
        raw_log = raw_log or ""
        main_sanitized, redactions = self._sanitize(raw_log)

        stderr_tail = ""
        stderr_sanitized = ""
        if stderr is not None and stderr.strip():
            stderr_sanitized, stderr_redactions = self._sanitize(stderr)
            redactions += stderr_redactions

        if stderr_sanitized:
            stderr_tail = self._build_stderr_tail(stderr_sanitized)
            analysis_source = (
                f"{main_sanitized}\n--- STDERR (last {self.stderr_tail_lines} lines) ---\n"
                f"{stderr_tail}"
            )
        else:
            stderr_tail = self._build_stderr_tail(main_sanitized)
            analysis_source = main_sanitized

        sanitized_log, was_truncated = self._truncate_middle(analysis_source, self.max_chars)
        sanitized_log = sanitized_log.strip()
        lines = sanitized_log.splitlines()

        exit_code = self._extract_exit_code(lines)
        exceptions = self._extract_exceptions(lines)
        stack_frames = self._extract_stack_frames(lines)
        error_lines = self._extract_error_lines(lines)
        referenced_files = self._extract_referenced_files(lines, stack_frames)
        cuda_oom_details = self._extract_cuda_oom_details(lines)
        shape_mismatch_details = self._extract_shape_mismatch_details(lines)
        missing_modules = self._extract_missing_modules(lines)
        missing_env_vars = self._extract_missing_env_vars(lines)
        category_hints = self._derive_category_hints(
            sanitized_log=sanitized_log,
            cuda_oom_details=cuda_oom_details,
            shape_mismatch_details=shape_mismatch_details,
            missing_modules=missing_modules,
            missing_env_vars=missing_env_vars,
        )

        return ParsedLog(
            raw_chars=len(raw_log),
            sanitized_chars=len(sanitized_log),
            was_truncated=was_truncated,
            secrets_redacted=redactions,
            exit_code=exit_code,
            exceptions=exceptions,
            stack_frames=stack_frames,
            error_lines=error_lines,
            referenced_files=referenced_files,
            stderr_tail=stderr_tail,
            cuda_oom_details=cuda_oom_details,
            shape_mismatch_details=shape_mismatch_details,
            missing_modules=missing_modules,
            missing_env_vars=missing_env_vars,
            category_hints=category_hints,
            sanitized_log=sanitized_log,
        )

    def _sanitize(self, text: str) -> tuple[str, int]:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        normalized = _ANSI_ESCAPE_RE.sub("", normalized)
        normalized = _CONTROL_CHARS_RE.sub("", normalized)

        redactions = 0
        for pattern, replacement in _SECRET_PATTERNS:
            normalized, count = pattern.subn(replacement, normalized)
            redactions += count
        return normalized, redactions

    def _build_stderr_tail(self, text: str) -> str:
        lines = text.splitlines()
        while lines and not lines[-1].strip():
            lines.pop()
        selected = lines[-self.stderr_tail_lines :]
        tail = "\n".join(line[:_MAX_ANALYSIS_LINE_CHARS] for line in selected)
        if len(tail) > _STDERR_TAIL_MAX_CHARS:
            tail = tail[-_STDERR_TAIL_MAX_CHARS:]
        return tail

    def _truncate_middle(self, text: str, max_chars: int) -> tuple[str, bool]:
        if len(text) <= max_chars:
            return text, False
        budget = max_chars - len(_TRUNCATION_MARKER)
        head_budget = max(1, budget // 4)
        tail_budget = budget - head_budget
        truncated = (
            text[:head_budget] + _TRUNCATION_MARKER + text[-tail_budget:]
        )
        return truncated, True

    def _extract_exit_code(self, lines: list[str]) -> int | None:
        found: int | None = None
        for line in lines:
            for pattern in _EXIT_CODE_PATTERNS:
                for match in pattern.finditer(line):
                    try:
                        found = int(match.group(1))
                    except ValueError:
                        continue
        return found

    def _extract_exceptions(self, lines: list[str]) -> list[str]:
        exceptions: list[str] = []
        seen: set[str] = set()
        for raw_line in lines:
            line = raw_line.strip()
            if not line or len(line) > 1_000:
                continue
            match = _EXCEPTION_LINE_RE.match(line)
            if not match:
                continue
            exception_type = match.group(1)
            message = (match.group(2) or "").strip()
            value = f"{exception_type}: {message}" if message else exception_type
            value = value[:600]
            if value not in seen:
                seen.add(value)
                exceptions.append(value)
            if len(exceptions) >= 30:
                break
        return exceptions

    def _extract_stack_frames(self, lines: list[str]) -> list[StackFrame]:
        frames: list[StackFrame] = []
        seen: set[tuple[str, int | None, str | None]] = set()
        for index, raw_line in enumerate(lines):
            frame: StackFrame | None = None
            line = raw_line.rstrip()
            python_match = _PYTHON_FRAME_RE.match(line)
            pytest_match = _PYTEST_FRAME_RE.match(line)
            shell_match = _SHELL_FRAME_RE.match(line)
            if python_match:
                code: str | None = None
                if index + 1 < len(lines):
                    candidate = lines[index + 1]
                    if candidate[:1].isspace() and candidate.strip():
                        stripped_candidate = candidate.strip()
                        if not _PYTHON_FRAME_RE.match(stripped_candidate):
                            code = stripped_candidate[:500]
                frame = StackFrame(
                    file=python_match.group("file")[:1000],
                    line=int(python_match.group("line")),
                    function=(python_match.group("function") or "").strip()[:300] or None,
                    code=code,
                )
            elif pytest_match:
                frame = StackFrame(
                    file=pytest_match.group("file")[:1000],
                    line=int(pytest_match.group("line")),
                    function=pytest_match.group("function")[:300],
                    code=None,
                )
            elif shell_match:
                frame = StackFrame(
                    file=shell_match.group("file")[:1000],
                    line=int(shell_match.group("line")),
                    function=None,
                    code=shell_match.group("code").strip()[:500],
                )

            if frame is None:
                continue
            key = (frame.file, frame.line, frame.function)
            if key in seen:
                continue
            seen.add(key)
            frames.append(frame)
            if len(frames) >= 80:
                break
        return frames

    def _extract_error_lines(self, lines: list[str]) -> list[str]:
        matches: list[str] = []
        seen: set[str] = set()
        for raw_line in lines:
            line = raw_line.strip()
            if not line or len(line) > 4_000 or not _ERROR_LINE_RE.search(line):
                continue
            value = line[:_MAX_ANALYSIS_LINE_CHARS]
            if value in seen:
                continue
            seen.add(value)
            matches.append(value)
            if len(matches) > 40:
                removed = matches.pop(0)
                seen.discard(removed)
        return matches

    def _extract_referenced_files(
        self, lines: list[str], frames: list[StackFrame]
    ) -> list[str]:
        references: list[str] = []
        seen: set[str] = set()

        def add(value: str) -> None:
            cleaned = value.strip().strip("'\"")
            if not cleaned or cleaned in seen or len(cleaned) > 500:
                return
            seen.add(cleaned)
            references.append(cleaned)

        for frame in frames:
            add(frame.file)
        for line in lines:
            for match in _FILE_REFERENCE_RE.finditer(line):
                add(match.group(1))
                if len(references) >= 50:
                    return references
            if _DOCKERFILE_RE.search(line):
                add("Dockerfile")
            if len(references) >= 50:
                break
        return references[:50]

    def _extract_cuda_oom_details(self, lines: list[str]) -> list[str]:
        oom_detected = any(_CUDA_OOM_RE.search(line) for line in lines)
        if not oom_detected:
            return []
        details: list[str] = []
        seen: set[str] = set()
        for raw_line in lines:
            line = raw_line.strip()
            if not line or not _OOM_DETAIL_RE.search(line):
                continue
            value = line[:_MAX_ANALYSIS_LINE_CHARS]
            if value not in seen:
                seen.add(value)
                details.append(value)
            if len(details) >= 15:
                break
        return details

    def _extract_shape_mismatch_details(self, lines: list[str]) -> list[str]:
        details: list[str] = []
        seen: set[str] = set()
        for raw_line in lines:
            line = raw_line.strip()
            if not line or not _SHAPE_MISMATCH_RE.search(line):
                continue
            value = line[:_MAX_ANALYSIS_LINE_CHARS]
            if value not in seen:
                seen.add(value)
                details.append(value)
            if len(details) >= 15:
                break
        return details

    def _extract_missing_modules(self, lines: list[str]) -> list[str]:
        modules: list[str] = []
        seen: set[str] = set()
        for line in lines:
            for match in _MISSING_MODULE_RE.finditer(line):
                module = match.group(1).rstrip(".")
                if module and module not in seen:
                    seen.add(module)
                    modules.append(module)
            if len(modules) >= 25:
                break
        return modules

    def _extract_missing_env_vars(self, lines: list[str]) -> list[str]:
        variables: list[str] = []
        seen: set[str] = set()
        for line in lines:
            for pattern in _MISSING_ENV_PATTERNS:
                for match in pattern.finditer(line):
                    name = match.group(1)
                    if name not in seen:
                        seen.add(name)
                        variables.append(name)
                    if len(variables) >= 25:
                        return variables
        return variables

    def _derive_category_hints(
        self,
        *,
        sanitized_log: str,
        cuda_oom_details: list[str],
        shape_mismatch_details: list[str],
        missing_modules: list[str],
        missing_env_vars: list[str],
    ) -> list[FailureCategory]:
        hints: list[FailureCategory] = []
        if cuda_oom_details:
            hints.append(FailureCategory.CUDA_OOM)
        if shape_mismatch_details:
            hints.append(FailureCategory.TENSOR_SHAPE_MISMATCH)
        if missing_modules or _DEPENDENCY_RE.search(sanitized_log):
            hints.append(FailureCategory.DEPENDENCY)
        if missing_env_vars:
            hints.append(FailureCategory.CONFIG_ENV)
        if _PERMISSION_RE.search(sanitized_log):
            hints.append(FailureCategory.LINUX_PERMISSION_PATH)
        if _TEST_FAILURE_RE.search(sanitized_log):
            hints.append(FailureCategory.TEST_ASSERTION)
        if not hints:
            hints.append(FailureCategory.UNKNOWN)
        return hints
