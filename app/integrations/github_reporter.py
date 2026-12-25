"""Markdown diagnostic report rendering and GitHub comment publishing."""

from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import Settings
from app.errors import GitHubReportingError
from app.schemas import (
    DiagnosisResponse,
    GitHubCommentResult,
    SandboxStatus,
)

MAX_COMMENT_CHARS = 65_000
_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _fence(text: str, language: str = "") -> str:
    longest_run = 0
    for match in re.finditer(r"`+", text):
        longest_run = max(longest_run, len(match.group(0)))
    fence = "`" * max(3, longest_run + 1)
    body = text.rstrip("\n")
    return f"{fence}{language}\n{body}\n{fence}"


def _inline_code(value: str) -> str:
    cleaned = value.replace("`", "'").replace("\n", " ").strip()
    return f"`{cleaned}`"


def _table_cell(value: str, limit: int = 300) -> str:
    cleaned = value.replace("|", "\\|").replace("\n", " ").strip()
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 3].rstrip() + "..."
    return cleaned


def _tail(text: str, limit: int = 4_000) -> str:
    if len(text) <= limit:
        return text
    return "... [output truncated] ...\n" + text[-limit:]


def _status_label(status: SandboxStatus) -> str:
    return {
        SandboxStatus.PASSED: "PASSED",
        SandboxStatus.FAILED: "FAILED",
        SandboxStatus.SKIPPED: "SKIPPED",
        SandboxStatus.ERROR: "ERROR",
    }[status]


class GitHubReporter:
    """Render TracePilot diagnoses as Markdown and post them to GitHub issues/PRs."""

    def __init__(self, settings: Settings, http_client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._http_client = http_client

    def format_report(self, response: DiagnosisResponse) -> str:
        """Build a sanitized, size-bounded Markdown diagnostic report."""
        lines: list[str] = [
            "## TracePilot Diagnosis",
            "",
            f"**Failure category:** {response.category.label} "
            f"(`{response.category.value}`) | "
            f"**Category confidence:** {response.category_confidence * 100:.0f}% | "
            f"**Root-cause confidence:** {response.root_cause_confidence * 100:.0f}%",
            "",
            f"**Request ID:** {_inline_code(response.request_id)} | "
            f"**Model:** {_inline_code(response.model or 'unknown')} | "
            f"**Latency:** {response.latency_ms / 1000:.2f}s",
            "",
            "### Summary",
            "",
            response.summary.strip(),
            "",
            "### Root Cause",
            "",
            response.root_cause.strip(),
            "",
            response.explanation.strip(),
            "",
            "### Affected Files",
            "",
        ]

        if response.affected_files:
            lines.extend(["| File | Symbols | Lines | Reason |", "| --- | --- | --- | --- |"])
            for affected in response.affected_files:
                symbols = ", ".join(affected.symbols) or "-"
                line_numbers = ", ".join(str(line) for line in affected.lines) or "-"
                lines.append(
                    f"| {_inline_code(affected.path)} | {_table_cell(symbols)} | "
                    f"{_table_cell(line_numbers, 80)} | {_table_cell(affected.reason)} |"
                )
        else:
            lines.append("_No affected files were identified._")
        lines.append("")

        lines.extend(["### Proposed Patch", ""])
        if response.patch:
            lines.append(_fence(response.patch, "diff"))
        else:
            lines.append("_No safe automated patch was generated._")
        lines.append("")

        lines.extend(["### Sandbox Verification", ""])
        verification = response.verification
        if verification is None:
            lines.append("Not requested.")
        else:
            lines.append(f"**Status:** `{_status_label(verification.status)}`")
            lines.append("")
            if verification.reason:
                lines.append(verification.reason.strip())
                lines.append("")
            metadata_lines: list[str] = []
            if verification.command:
                metadata_lines.append(f"- Command: {_inline_code(verification.command)}")
            if verification.image:
                metadata_lines.append(f"- Image: {_inline_code(verification.image)}")
            if verification.patch_applied is not None:
                metadata_lines.append(f"- Patch applied: `{verification.patch_applied}`")
            if verification.exit_code is not None:
                metadata_lines.append(f"- Verification exit code: `{verification.exit_code}`")
            if verification.container_exit_code is not None:
                metadata_lines.append(
                    f"- Container exit code: `{verification.container_exit_code}`"
                )
            metadata_lines.append(f"- Timed out: `{verification.timed_out}`")
            metadata_lines.append(f"- Duration: {verification.duration_seconds:.2f}s")
            lines.extend(metadata_lines)
            for label, output in (("stdout", verification.stdout), ("stderr", verification.stderr)):
                if output.strip():
                    lines.extend(["", f"<details><summary>Sandbox {label}</summary>", ""])
                    lines.append(_fence(_tail(output), "text"))
                    lines.extend(["", "</details>"])
        lines.append("")

        lines.extend(["### Remediation Steps", ""])
        if response.remediation_steps:
            for index, step in enumerate(response.remediation_steps, start=1):
                lines.append(f"{index}. {step.strip()}")
        else:
            lines.append("_No remediation steps were generated._")
        lines.append("")

        lines.extend(["### Retrieved Context", ""])
        if response.references:
            for reference in response.references[:12]:
                symbol = f" `{reference.symbol}`" if reference.symbol else ""
                lines.append(
                    f"- `{reference.path}:{reference.start_line}-{reference.end_line}`"
                    f"{symbol} ({reference.source_type.value}, {reference.kind}, "
                    f"RRF {reference.rrf_score:.5f})"
                )
        else:
            lines.append("_No repository or runbook context was available._")
        lines.append("")

        if response.warnings:
            lines.extend(["### Warnings", ""])
            lines.extend(f"- {warning.strip()}" for warning in response.warnings)
            lines.append("")

        signals: dict[str, Any] = {
            "exit_code": response.parsed_log.exit_code,
            "exceptions": response.parsed_log.exceptions[:8],
            "category_hints": [hint.value for hint in response.parsed_log.category_hints],
            "missing_modules": response.parsed_log.missing_modules,
            "missing_env_vars": response.parsed_log.missing_env_vars,
            "cuda_oom_details": response.parsed_log.cuda_oom_details[:3],
            "shape_mismatch_details": response.parsed_log.shape_mismatch_details[:3],
            "referenced_files": response.parsed_log.referenced_files[:10],
            "stack_frames": [
                f"{frame.file}:{frame.line or '?'} in {frame.function or '<unknown>'}"
                for frame in response.parsed_log.stack_frames[:8]
            ],
            "secrets_redacted": response.parsed_log.secrets_redacted,
        }
        lines.extend(
            [
                "<details><summary>Parsed failure signals</summary>",
                "",
                _fence(json.dumps(signals, indent=2, ensure_ascii=False), "json"),
                "",
                "</details>",
                "",
                f"_Generated by TracePilot. Diagnosis request `{response.request_id}`._",
            ]
        )

        report = "\n".join(lines).strip() + "\n"
        if len(report) > MAX_COMMENT_CHARS:
            marker = "\n\n... [report truncated to fit GitHub comment limits] ...\n"
            report = report[: MAX_COMMENT_CHARS - len(marker)].rstrip() + marker
        return report

    def post_comment(
        self,
        response: DiagnosisResponse,
        *,
        repository: str,
        pr_number: int | None = None,
        issue_number: int | None = None,
    ) -> GitHubCommentResult:
        """Post the diagnostic report to a GitHub PR or issue and return its URL."""
        if not self.settings.github_configured:
            raise GitHubReportingError(
                "GitHub reporting is not configured. Set TRACEPILOT_GITHUB_TOKEN or GITHUB_TOKEN."
            )
        _validate_repository(repository)
        if (pr_number is None) == (issue_number is None):
            raise GitHubReportingError("Specify exactly one of pr_number or issue_number")
        target = pr_number if pr_number is not None else issue_number
        if not isinstance(target, int) or target < 1:
            raise GitHubReportingError("GitHub issue/PR number must be a positive integer")

        assert self.settings.github_token is not None
        token = self.settings.github_token.get_secret_value().strip()
        api_url = self.settings.github_api_url.rstrip("/")
        parsed_url = urlparse(api_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise GitHubReportingError("TRACEPILOT_GITHUB_API_URL must be an http(s) URL")

        endpoint = f"{api_url}/repos/{repository}/issues/{target}/comments"
        body = response.report_markdown or self.format_report(response)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "TracePilot/0.1",
        }

        created_client = self._http_client is None
        client = self._http_client or httpx.Client(
            timeout=self.settings.github_timeout_seconds,
        )
        try:
            return self._post_with_retries(client, endpoint, headers, body)
        finally:
            if created_client:
                client.close()

    def _post_with_retries(
        self,
        client: httpx.Client,
        endpoint: str,
        headers: dict[str, str],
        body: str,
    ) -> GitHubCommentResult:
        max_attempts = 3
        last_error = "GitHub comment request failed"
        for attempt in range(1, max_attempts + 1):
            try:
                http_response = client.post(endpoint, headers=headers, json={"body": body})
            except httpx.HTTPError as exc:
                last_error = f"GitHub request failed: {type(exc).__name__}: {str(exc)[:300]}"
                if attempt < max_attempts:
                    time.sleep(0.5 * (2 ** (attempt - 1)))
                    continue
                raise GitHubReportingError(last_error) from exc

            status = http_response.status_code
            if 200 <= status < 300:
                comment_url: str | None = None
                try:
                    payload = http_response.json()
                    if isinstance(payload, dict) and isinstance(payload.get("html_url"), str):
                        comment_url = payload["html_url"]
                except ValueError:
                    comment_url = None
                return GitHubCommentResult(
                    posted=True,
                    url=comment_url,
                    status_code=status,
                    message="Diagnostic report posted to GitHub.",
                )

            detail = _github_error_detail(http_response)
            if status in _TRANSIENT_STATUS_CODES and attempt < max_attempts:
                delay = _retry_delay(http_response, attempt)
                time.sleep(delay)
                last_error = f"GitHub API returned HTTP {status}: {detail}"
                continue
            raise GitHubReportingError(f"GitHub comment failed with HTTP {status}: {detail}")

        raise GitHubReportingError(last_error)


def _github_error_detail(http_response: httpx.Response) -> str:
    try:
        payload = http_response.json()
        if isinstance(payload, dict):
            message = payload.get("message")
            if isinstance(message, str):
                return message[:400]
    except ValueError:
        pass
    return http_response.text.strip()[:400] or "no response detail"


def _retry_delay(http_response: httpx.Response, attempt: int) -> float:
    retry_after = http_response.headers.get("Retry-After")
    if retry_after:
        try:
            return max(0.0, min(float(retry_after), 5.0))
        except ValueError:
            pass
    return 0.5 * (2 ** (attempt - 1))


def _validate_repository(repository: str) -> None:
    if not _REPOSITORY_RE.fullmatch(repository):
        raise GitHubReportingError("repository must be in owner/name form")
    owner, name = repository.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise GitHubReportingError("repository contains an invalid path segment")
