"""FastAPI application factory and HTTP endpoints for TracePilot."""

from __future__ import annotations

import asyncio
import hmac
import inspect
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.agent.auto_capture import (
    TestCommandRunner,
    apply_captured_failure,
    build_healthy_response,
    repository_display_name,
)
from app.agent.orchestrator import DiagnosisOrchestrator, StageCallback, emit_stage
from app.config import Settings, get_settings
from app.errors import TestCommandError, TracePilotError
from app.ingestion.github_repos import GitHubRepoCloner
from app.ingestion.repo_indexer import RepoIndexer
from app.rag.embeddings import SentenceTransformerEmbedder
from app.rag.retriever import HybridRetriever
from app.schemas import (
    DiagnosisRequest,
    DiagnosisResponse,
    ErrorResponse,
    HealthResponse,
    IndexRequest,
    IndexResponse,
)

logger = logging.getLogger(__name__)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
_UI_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
}


def _sse_frame(event: dict[str, Any]) -> str:
    """Serialize one Server-Sent Events data frame."""
    return f"data: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _accepts_stage_callback(orchestrator: DiagnosisOrchestrator) -> bool:
    """Whether an orchestrator's diagnose method accepts the optional on_stage keyword."""
    try:
        parameters = inspect.signature(orchestrator.diagnose).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        parameter.name == "on_stage" or parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )


async def require_api_auth(request: Request) -> None:
    """Enforce optional bearer-token authentication for mutating API routes."""
    settings: Settings = request.app.state.settings
    if not settings.api_auth_enabled:
        return
    assert settings.api_auth_token is not None
    expected = settings.api_auth_token.get_secret_value().strip()
    authorization = request.headers.get("authorization", "")
    scheme, _, supplied = authorization.partition(" ")
    supplied = supplied.strip()
    if scheme.lower() != "bearer" or not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def create_app(
    settings: Settings | None = None,
    *,
    orchestrator: DiagnosisOrchestrator | None = None,
    indexer: RepoIndexer | None = None,
    github_cloner: GitHubRepoCloner | None = None,
    command_runner: TestCommandRunner | None = None,
    frontend_dir: Path | str | None = None,
) -> FastAPI:
    """Create a configured FastAPI application. Heavy model loading remains lazy."""
    active_settings = settings or get_settings()
    app = FastAPI(
        title=active_settings.app_name,
        version=__version__,
        description="Autonomous CI/CD and ML failure debugging agent",
        docs_url="/docs",
        redoc_url=None,
    )
    if frontend_dir is not None:
        resolved_frontend = Path(frontend_dir).resolve()
    else:
        cwd_frontend = (Path.cwd() / "frontend").resolve()
        resolved_frontend = cwd_frontend if cwd_frontend.is_dir() else FRONTEND_DIR

    shared_embedder = SentenceTransformerEmbedder(
        active_settings.embedding_model,
        device=active_settings.embedding_device,
        batch_size=active_settings.embedding_batch_size,
    )
    app.state.settings = active_settings
    app.state.lock = threading.RLock()
    app.state.embedder = shared_embedder
    app.state.frontend_dir = resolved_frontend if resolved_frontend.is_dir() else None
    app.state.indexer = indexer or RepoIndexer(active_settings, shared_embedder)
    app.state.github_cloner = github_cloner or GitHubRepoCloner(active_settings)
    app.state.command_runner = command_runner or TestCommandRunner(active_settings)
    if orchestrator is None:
        retriever = HybridRetriever(active_settings, shared_embedder)
        app.state.orchestrator = DiagnosisOrchestrator(active_settings, retriever=retriever)
    else:
        app.state.orchestrator = orchestrator

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        incoming = request.headers.get("x-request-id", "").strip()
        request_id = incoming if _REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            for header, value in _UI_SECURITY_HEADERS.items():
                response.headers.setdefault(header, value)
        else:
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    def _request_id(request: Request) -> str:
        return str(getattr(request.state, "request_id", "") or uuid.uuid4().hex)

    @app.exception_handler(TracePilotError)
    async def tracepilot_error_handler(request: Request, exc: TracePilotError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.warning("TracePilot error %s on %s: %s", exc.code, request.url.path, exc)
        body = ErrorResponse(
            detail=str(exc),
            code=exc.code,
            request_id=_request_id(request),
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        location = ".".join(
            str(part) for part in first.get("loc", ()) if part not in {"body", "query", "path"}
        )
        message = str(first.get("msg", "Invalid request"))
        detail = f"{location}: {message}" if location else message
        body = ErrorResponse(
            detail=detail[:1000],
            code="request_validation_error",
            request_id=_request_id(request),
        )
        return JSONResponse(status_code=422, content=body.model_dump(mode="json"))

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        body = ErrorResponse(
            detail=detail,
            code=f"http_{exc.status_code}",
            request_id=_request_id(request),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = _request_id(request)
        logger.exception("Unhandled error on %s (request %s)", request.url.path, request_id)
        body = ErrorResponse(
            detail="Internal server error",
            code="internal_error",
            request_id=request_id,
        )
        return JSONResponse(
            status_code=500,
            content=body.model_dump(mode="json"),
            headers={"X-Request-ID": request_id},
        )

    if app.state.frontend_dir is not None:
        app.mount(
            "/static",
            StaticFiles(directory=str(app.state.frontend_dir)),
            name="static",
        )

    @app.get("/", include_in_schema=False)
    def root() -> Any:
        frontend_path: Path | None = app.state.frontend_dir
        if frontend_path is not None:
            index_file = frontend_path / "index.html"
            if index_file.is_file():
                return FileResponse(
                    index_file,
                    media_type="text/html",
                    headers={"Cache-Control": "no-cache"},
                )
        return {
            "name": active_settings.app_name,
            "version": __version__,
            "health": "/healthz",
            "docs": "/docs",
        }

    @app.get("/healthz", response_model=HealthResponse, tags=["system"])
    def health(request: Request) -> HealthResponse:
        current: Settings = request.app.state.settings
        return HealthResponse(
            app=current.app_name,
            version=__version__,
            llm_configured=current.llm_configured,
            github_configured=current.github_configured,
            sandbox_enabled=current.sandbox_enabled,
            auth_enabled=current.api_auth_enabled,
        )

    @app.post(
        "/api/v1/index",
        response_model=IndexResponse,
        dependencies=[Depends(require_api_auth)],
        tags=["repository"],
    )
    def index_repository(payload: IndexRequest, request: Request) -> IndexResponse:
        current_indexer: RepoIndexer = request.app.state.indexer
        target: str | Path = payload.repo_path
        if payload.github_url:
            current_cloner: GitHubRepoCloner = request.app.state.github_cloner
            target = current_cloner.clone(payload.github_url, github_ref=payload.github_ref)
        return current_indexer.index_repository(
            target,
            include_runbooks=payload.include_runbooks,
        )

    def _run_diagnosis(
        payload: DiagnosisRequest,
        request: Request,
        *,
        on_stage: StageCallback | None = None,
    ) -> DiagnosisResponse:
        active_orchestrator: DiagnosisOrchestrator = request.app.state.orchestrator
        current_settings: Settings = request.app.state.settings
        request_id = _request_id(request)
        prepared = payload
        cloned_repo: Path | None = None
        if payload.github_url:
            emit_stage(on_stage, "cloning")
            current_cloner: GitHubRepoCloner = request.app.state.github_cloner
            cloned_repo = current_cloner.clone(
                payload.github_url, github_ref=payload.github_ref
            )
            prepared = prepared.model_copy(update={"repo_path": str(cloned_repo)})

        if not (prepared.raw_log or "").strip():
            if not prepared.test_command:
                raise TestCommandError(
                    "raw_log is empty and no test_command was provided for auto-capture"
                )
            resolved_repo = current_settings.resolve_repo_path(prepared.repo_path)
            current_runner: TestCommandRunner = request.app.state.command_runner
            captured = current_runner.run(resolved_repo, prepared.test_command)
            if captured.passed:
                emit_stage(on_stage, "reporting")
                return build_healthy_response(
                    captured,
                    request_id=request_id,
                    repository=repository_display_name(prepared, resolved_repo),
                )
            prepared = apply_captured_failure(prepared, captured)

        if cloned_repo is not None:
            emit_stage(on_stage, "indexing")
            current_indexer: RepoIndexer = request.app.state.indexer
            current_indexer.index_repository(cloned_repo, include_runbooks=True)

        if on_stage is not None and _accepts_stage_callback(active_orchestrator):
            return active_orchestrator.diagnose(
                prepared, request_id=request_id, on_stage=on_stage
            )
        return active_orchestrator.diagnose(prepared, request_id=request_id)

    @app.post(
        "/api/v1/diagnose",
        response_model=DiagnosisResponse,
        dependencies=[Depends(require_api_auth)],
        tags=["diagnosis"],
    )
    def diagnose(payload: DiagnosisRequest, request: Request) -> DiagnosisResponse:
        return _run_diagnosis(payload, request)

    @app.post(
        "/api/v1/diagnose/stream",
        dependencies=[Depends(require_api_auth)],
        tags=["diagnosis"],
    )
    async def diagnose_stream(
        payload: DiagnosisRequest, request: Request
    ) -> StreamingResponse:
        request_id = _request_id(request)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        started = time.perf_counter()

        def on_stage(stage: str, message: str) -> None:
            event = {
                "type": "stage",
                "stage": stage,
                "message": message,
                "elapsed_ms": round((time.perf_counter() - started) * 1_000, 2),
            }
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def produce() -> None:
            event: dict[str, Any]
            try:
                response = _run_diagnosis(payload, request, on_stage=on_stage)
                event = {
                    "type": "result",
                    "payload": response.model_dump(mode="json"),
                }
            except TracePilotError as exc:
                if exc.status_code >= 500:
                    logger.warning(
                        "TracePilot stream error %s on %s: %s",
                        exc.code,
                        request.url.path,
                        exc,
                    )
                event = {
                    "type": "error",
                    "detail": str(exc),
                    "code": exc.code,
                }
            except Exception:
                logger.exception(
                    "Unhandled streaming error on %s (request %s)",
                    request.url.path,
                    request_id,
                )
                event = {
                    "type": "error",
                    "detail": "Internal server error",
                    "code": "internal_error",
                }
            loop.call_soon_threadsafe(queue.put_nowait, event)
            loop.call_soon_threadsafe(queue.put_nowait, None)

        worker = asyncio.create_task(asyncio.to_thread(produce))

        async def event_stream() -> AsyncIterator[str]:
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield _sse_frame(item)
            finally:
                if not worker.done():
                    await asyncio.shield(worker)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return app


app = create_app()
