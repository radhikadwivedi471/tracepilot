"""Typer command-line interface for diagnosing failures, indexing repos, and serving."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import typer
from pydantic import ValidationError

from app.agent.orchestrator import DiagnosisOrchestrator
from app.config import Settings, get_settings
from app.errors import TracePilotError
from app.ingestion.repo_indexer import RepoIndexer
from app.schemas import DiagnosisRequest

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="TracePilot: autonomous CI/CD and ML failure debugging agent.",
)


def _load_settings() -> Settings:
    return get_settings()


def _build_indexer(settings: Settings) -> RepoIndexer:
    return RepoIndexer(settings)


def _build_orchestrator(settings: Settings) -> DiagnosisOrchestrator:
    return DiagnosisOrchestrator(settings)


def _create_app(settings: Settings) -> Any:
    from app.main import create_app

    return create_app(settings)


def _format_validation_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors()[:5]:
        location = ".".join(str(part) for part in error.get("loc", ())) or "request"
        message = str(error.get("msg", "invalid value"))
        parts.append(f"{location}: {message}")
    return "; ".join(parts)


def _read_text_file(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        typer.echo(f"Error: could not read {label} {path}: {exc}", err=True)
        raise typer.Exit(code=2) from exc


@app.callback()
def _callback() -> None:
    settings = _load_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.command()
def diagnose(
    log_file: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="Path to the failed CI/ML log file.",
    ),
    repo_path: Path = typer.Option(
        Path("."),
        "--repo",
        "-r",
        exists=True,
        file_okay=False,
        readable=True,
        help="Repository root used for retrieval and optional sandbox verification.",
    ),
    stderr_file: Path | None = typer.Option(
        None,
        "--stderr-file",
        exists=True,
        dir_okay=False,
        readable=True,
        help="Optional additional stderr log file.",
    ),
    verify_command: str | None = typer.Option(
        None,
        "--verify-command",
        "-c",
        help="Verification command to run in the sandbox after applying the patch.",
    ),
    verify_in_sandbox: bool = typer.Option(
        False,
        "--sandbox/--no-sandbox",
        help="Apply the generated patch and run the verification command in Docker.",
    ),
    repository: str | None = typer.Option(
        None,
        "--repository",
        help="GitHub repository in owner/name form (required with --post-comment).",
    ),
    pr_number: int | None = typer.Option(
        None,
        "--pr-number",
        help="GitHub pull request number to comment on.",
    ),
    issue_number: int | None = typer.Option(
        None,
        "--issue-number",
        help="GitHub issue number to comment on.",
    ),
    post_comment: bool = typer.Option(
        False,
        "--post-comment/--no-post-comment",
        help="Post the diagnostic report as a GitHub PR or issue comment.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the complete diagnosis response as JSON instead of Markdown.",
    ),
) -> None:
    """Diagnose a failed log with repository/runbook context and optional verification."""
    log_text = _read_text_file(log_file, "log file")
    stderr_text = (
        _read_text_file(stderr_file, "stderr file") if stderr_file is not None else None
    )
    try:
        request = DiagnosisRequest(
            log=log_text,
            stderr=stderr_text,
            repo_path=str(repo_path),
            verify_command=verify_command,
            verify_in_sandbox=verify_in_sandbox,
            repository=repository,
            pr_number=pr_number,
            issue_number=issue_number,
            post_comment=post_comment,
        )
    except ValidationError as exc:
        typer.echo(
            f"Error: invalid arguments: {_format_validation_error(exc)}",
            err=True,
        )
        raise typer.Exit(code=2) from exc

    settings = _load_settings()
    try:
        response = _build_orchestrator(settings).diagnose(request)
    except TracePilotError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(response.model_dump_json(indent=2))
        return

    typer.echo((response.report_markdown or "").rstrip("\n"))
    if response.comment_url:
        typer.echo(f"GitHub comment: {response.comment_url}")


@app.command()
def index(
    repo_path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        help="Repository root to index for retrieval.",
    ),
    include_runbooks: bool = typer.Option(
        True,
        "--runbooks/--no-runbooks",
        help="Include built-in/configured runbooks in the vector index.",
    ),
) -> None:
    """Index repository source code and runbooks for hybrid retrieval."""
    settings = _load_settings()
    try:
        result = _build_indexer(settings).index_repository(
            repo_path,
            include_runbooks=include_runbooks,
        )
    except TracePilotError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"Indexed {result.files_indexed} files into {result.code_chunks} code chunks "
        f"and {result.runbook_chunks} runbook chunks "
        f"({result.removed_chunks} stale chunks removed) in {result.duration_seconds:.2f}s"
    )
    typer.echo(f"Repository ID: {result.repo_id}")


@app.command()
def serve(
    host: str | None = typer.Option(None, "--host", help="Bind host (defaults to settings)."),
    port: int | None = typer.Option(None, "--port", help="Bind port (defaults to settings)."),
    log_level: str | None = typer.Option(
        None,
        "--log-level",
        help="Uvicorn log level (defaults to configured log level).",
    ),
) -> None:
    """Run the TracePilot FastAPI service and web UI."""
    settings = _load_settings()
    active_host = host or settings.host
    active_port = port if port is not None else settings.port
    if not 1 <= active_port <= 65535:
        typer.echo("Error: port must be between 1 and 65535", err=True)
        raise typer.Exit(code=2)

    application = _create_app(settings)
    import uvicorn

    uvicorn.run(
        application,
        host=active_host,
        port=active_port,
        log_level=(log_level or settings.log_level).lower(),
    )


if __name__ == "__main__":
    app()
