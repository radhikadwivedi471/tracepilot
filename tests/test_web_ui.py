"""Phase 4 tests for the built React UI, static assets, and security headers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.config import Settings
from app.main import FRONTEND_DIR, create_app

SOURCE_DIR = FRONTEND_DIR.parent / "frontend-src" / "src"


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
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _app(tmp_path: Path, *, frontend_dir: Path | str | None = None) -> Any:
    return create_app(
        _settings(tmp_path),
        orchestrator=object(),  # type: ignore[arg-type]
        indexer=object(),  # type: ignore[arg-type]
        frontend_dir=frontend_dir,
    )


def test_root_serves_tracepilot_ui_with_security_headers(tmp_path: Path) -> None:
    app = _app(tmp_path, frontend_dir=FRONTEND_DIR)
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-request-id"]
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "connect-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp

    html = response.text
    assert "<title>TracePilot" in html
    assert '<div id="root"></div>' in html
    assert "<script>" not in html
    scripts = re.findall(r"<script\b[^>]*>", html)
    assert scripts
    assert all('src="/static/' in tag for tag in scripts)
    assert 'src="/static/app.js"' in html
    assert 'href="/static/styles.css"' in html
    assert re.search(r'(?:src|href)=["\']https?://', html) is None


def test_static_assets_are_served_locally_with_security_headers(tmp_path: Path) -> None:
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    asset_paths = sorted(set(re.findall(r'(?:src|href)="/(static/[^"]+)"', html)))
    assert "static/app.js" in asset_paths
    assert "static/styles.css" in asset_paths

    app = _app(tmp_path, frontend_dir=FRONTEND_DIR)
    with TestClient(app) as client:
        for asset_path in asset_paths:
            response = client.get(f"/{asset_path}")
            assert response.status_code == 200, asset_path
            expected_type = "javascript" if asset_path.endswith(".js") else "text/css"
            assert expected_type in response.headers["content-type"]
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["referrer-policy"] == "no-referrer"
            assert response.headers["x-frame-options"] == "DENY"
            assert "default-src 'self'" in response.headers["content-security-policy"]
            assert response.headers["x-request-id"]

        css_response = client.get("/static/styles.css")
        assert ":root" in css_response.text
        assert "http://" not in css_response.text
        assert "https://" not in css_response.text
        font_urls = re.findall(r"url\(([^)]+)\)", css_response.text)
        assert font_urls
        for raw_url in font_urls:
            clean_url = raw_url.strip().strip("\"'")
            assert clean_url.startswith(("./assets/", "/static/assets/")), clean_url
            asset_name = clean_url.rsplit("/", 1)[-1]
            assert (FRONTEND_DIR / "assets" / asset_name).is_file(), asset_name


def test_built_javascript_contains_ui_contract_strings(tmp_path: Path) -> None:
    script = (FRONTEND_DIR / "app.js").read_text(encoding="utf-8")
    for needle in (
        "/api/v1/diagnose",
        "/api/v1/diagnose/stream",
        "/api/v1/index",
        "/healthz",
        "Authorization",
        "Bearer",
        "raw_log",
        "github_url",
        "test_command",
        "verify_in_sandbox",
        "verify_command",
        "post_comment",
        "pr_number",
        "issue_number",
        "sessionStorage",
        "getReader",
        "TextDecoder",
        "Launch Console",
        "Try 1-Click Sample Failure",
        "Autonomous CI/CD & ML",
        "Hybrid RAG",
        "93.3% Recall@5",
        "100% Category Accuracy",
        "All Checks Passed",
        "No Errors Found",
        "Run Diagnosis",
        "Index Repo",
        "Unified Diff",
        "Remediation & Report",
        "Ingest & Index",
        "Hybrid RAG Retrieval",
        "Agentic Triage & RCA",
        "Patch & Sandbox Verify",
        "Cloning repo...",
        "AST indexing...",
        "Hybrid RAG search...",
        "Synthesizing patch...",
        "Stage latency",
        "Copy git apply command",
        "git apply tracepilot-fix.patch",
        "createObjectURL",
        "Blob(",
        "ctrlKey",
        "metaKey",
    ):
        assert needle in script, needle

    app = _app(tmp_path, frontend_dir=FRONTEND_DIR)
    with TestClient(app) as client:
        response = client.get("/static/app.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]


def test_frontend_source_keeps_tokens_in_memory_and_history_in_session_storage() -> None:
    source_files = sorted(
        path
        for path in SOURCE_DIR.rglob("*")
        if path.suffix in {".ts", ".tsx"} and path.is_file()
    )
    assert source_files
    for path in source_files:
        text = path.read_text(encoding="utf-8")
        assert "localStorage" not in text, path
        assert "document.cookie" not in text, path
        if "sessionStorage" in text:
            assert path.name == "history.ts", path

    history_source = (SOURCE_DIR / "lib" / "history.ts").read_text(encoding="utf-8")
    assert "sessionStorage" in history_source
    assert "token" not in history_source.lower()


def test_root_uses_repository_frontend_when_cwd_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with TestClient(_app(tmp_path)) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'id="root"' in response.text
    assert 'src="/static/app.js"' in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_missing_frontend_returns_json_fallback_and_no_static_mount(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path, frontend_dir=tmp_path / "missing-frontend")
    with TestClient(app) as client:
        root = client.get("/")
        static = client.get("/static/app.js")

    assert root.status_code == 200
    assert root.headers["content-type"].startswith("application/json")
    assert root.json() == {
        "name": "TracePilot",
        "version": __version__,
        "health": "/healthz",
        "docs": "/docs",
    }
    assert "default-src 'self'" in root.headers["content-security-policy"]
    assert static.status_code == 404
    assert static.json()["code"] == "http_404"


def test_static_server_blocks_path_traversal(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("do not serve", encoding="utf-8")
    frontend = FRONTEND_DIR
    app = _app(tmp_path, frontend_dir=frontend)
    with TestClient(app) as client:
        traversal = client.get("/static/%2e%2e/%2e%2e/app/main.py")

    assert traversal.status_code == 404
    assert "create_app" not in traversal.text
