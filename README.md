# TracePilot

[![CI](https://github.com/radhikadwivedi471/tracepilot/actions/workflows/ci.yml/badge.svg)](https://github.com/radhikadwivedi471/tracepilot/actions/workflows/ci.yml)

TracePilot is an autonomous CI/CD and ML failure debugging agent. It parses failed logs, retrieves relevant source code and operational runbooks with hybrid RAG, asks an OpenAI-compatible LLM for structured triage and a root-cause analysis, proposes a validated patch, optionally verifies that patch in a locked-down Docker container, and can report the result to GitHub.

It ships with a FastAPI service, a self-hosted web UI, a Typer CLI, six built-in runbooks, a 30-case evaluation benchmark, and GitHub Actions workflows.

## Features

- **Failure classification and log parsing**: tensor shape mismatches, CUDA OOM, configuration/env errors, test assertions, Linux permission/path issues, and dependency/import failures.
- **Hybrid retrieval**: ChromaDB dense embeddings plus BM25 lexical retrieval fused with Reciprocal Rank Fusion (RRF).
- **Runbooks**: six Markdown runbooks for the supported failure categories, indexed alongside repository code.
- **Structured LLM pipeline**: provider-agnostic OpenAI-compatible client with JSON-mode structured outputs, retries, confidence scores, citations, affected files, remediation steps, and a Markdown report.
- **Patch safety**: patches must be repository-relative unified diffs; malformed, absolute, traversal, or unsupported patches are rejected before verification.
- **Optional Docker sandbox**: copies a bounded repository snapshot into a fresh container, applies the patch, and runs the verification command with network isolation, dropped capabilities, resource limits, and a timeout.
- **GitHub reporting**: optionally posts the diagnostic report as a PR or issue comment.
- **GitHub URL ingestion**: optionally shallow-clone a public GitHub repository URL into managed storage (with an optional branch or tag via `github_ref`), index it automatically, and use that clone as the repository context.
- **Auto-capture failures**: when no log is supplied, optionally run a single-line test command locally without a shell, capture non-zero stdout/stderr, and feed it into the diagnosis pipeline.
- **Web UI and CLI**: paste/upload a log, enter a GitHub URL or repository path, run a command to auto-capture a failure, toggle sandbox verification, inspect the patch and references, and download/copy the report.
- **Benchmark**: 30 labeled cases with smoke (offline) and live (real pipeline) modes that never count missing, skipped, or errored verification as a pass.

## Architecture

```text
GitHub URL + optional github_ref ──► managed shallow clone
test_command (optional) ──► local auto-capture ──► captured failure log
                                                        │
failure log ──► LogParser ──► HybridRetriever (Chroma + BM25) ──► LLM triage
                                │
                    repo files + runbooks
                                │
                                ▼
                    LLM root-cause analysis + patch
                                │
                 ┌──────────────┴──────────────┐
                 ▼                             ▼
       patch validation            optional Docker sandbox
                 │                             │
                 └──────────────┬──────────────┘
                                ▼
                 Markdown/JSON report + GitHub comment
```

Key paths:

| Path | Purpose |
| --- | --- |
| `app/main.py` | FastAPI app, API routes, auth, error envelopes, UI/static serving |
| `app/config.py` | Environment/`.env` settings, repo root access control |
| `app/schemas.py` | Strict API and agent data models |
| `app/errors.py` | Stable error types and codes |
| `app/ingestion/log_parser.py` | Failure-log parsing and category hints |
| `app/ingestion/github_repos.py` | Public GitHub URL validation, `github_ref` validation, managed shallow clones |
| `app/ingestion/repo_indexer.py` | Bounded repository scanning, AST-aware Python & line chunking, Chroma indexing |
| `app/rag/embeddings.py`, `app/rag/retriever.py` | SentenceTransformers embeddings, BM25 and RRF hybrid retrieval |
| `app/agent/llm.py`, `app/agent/prompts.py` | OpenAI-compatible client and structured prompts |
| `app/agent/auto_capture.py` | Local single-line test-command execution and healthy responses |
| `app/agent/orchestrator.py` | End-to-end diagnose, patch validation, sandbox orchestration, reporting |
| `app/agent/sandbox.py` | Ephemeral Docker verification |
| `app/integrations/github_reporter.py` | GitHub PR/issue comments |
| `cli/tracepilot_cli.py` | `tracepilot` CLI (`diagnose`, `index`, `serve`) |
| `runbooks/` | Built-in operational guidance for each failure category |
| `frontend-src/` | React 18 + TypeScript + Vite + Tailwind source for the UI |
| `frontend/` | Built, self-hosted UI assets served by FastAPI under `/static` (local fonts, no CDN) |
| `eval/` | 30-case dataset, fixtures, smoke/live benchmark runner |
| `tests/` | Unit, API, CLI, UI, sandbox, and benchmark tests |
| `.github/workflows/` | CI, Eval Benchmark, and Dogfood Diagnose workflows |

## Quick Start

Requires Python 3.11+. Rebuilding the frontend requires Node 20+.

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env
```

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
cp .env.example .env
```

Edit `.env` and set at least an LLM API key:

```dotenv
LLM_API_KEY=your-key
LLM_MODEL=gpt-4o-mini
# Optional for non-OpenAI OpenAI-compatible endpoints:
# LLM_BASE_URL=https://api.groq.com/openai/v1
```

`TRACEPILOT_LLM_API_KEY`, `TRACEPILOT_LLM_BASE_URL`, and `TRACEPILOT_LLM_MODEL` are also accepted, as are `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `OPENAI_MODEL` for the corresponding fields. Any OpenAI-compatible chat-completions endpoint works:

```dotenv
# OpenAI (default base URL https://api.openai.com/v1)
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini

# Groq
LLM_API_KEY=gsk_...
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b

# OpenRouter
LLM_API_KEY=sk-or-...
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=openai/gpt-4o-mini

# Ollama on the host (use a non-empty placeholder key; from Compose use
# http://host.docker.internal:11434/v1 instead of localhost)
LLM_API_KEY=ollama
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen2.5-coder:7b
```

See `.env.example` for all settings, retry/timeout/temperature controls, and GitHub/sandbox options. Never commit a real `.env` file.

Start the service and UI:

```powershell
tracepilot serve
```

- Web UI: `http://127.0.0.1:8000/`
- Health check: `http://127.0.0.1:8000/healthz`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

## CLI

```powershell
# Index a repository for retrieval
tracepilot index .\path\to\repo

# Diagnose a failed log using the current directory as repository context
tracepilot diagnose .\failure.log --repo .\path\to\repo

# Print machine-readable JSON
tracepilot diagnose .\failure.log --repo .\path\to\repo --json

# Include a separate stderr file
tracepilot diagnose .\failure.log --stderr-file .\stderr.log --repo .\path\to\repo

# Verify the proposed patch and run a command in Docker
tracepilot diagnose .\failure.log --repo .\path\to\repo `
  --verify-command "pytest -q tests/test_model.py" --sandbox

# Post the report to a GitHub PR or issue
tracepilot diagnose .\failure.log --repo .\path\to\repo `
  --repository owner/repo --pr-number 42 --post-comment
```

CLI exit codes: `0` success, `1` diagnosis/infrastructure failure, `2` invalid arguments or unreadable input. `--post-comment` requires `GITHUB_TOKEN` or `TRACEPILOT_GITHUB_TOKEN` with permission to write PR/issue comments. With `--post-comment`, pass `--repository owner/name` and exactly one of `--pr-number` or `--issue-number`.

## API

If `TRACEPILOT_API_AUTH_TOKEN` is set, mutating endpoints require `Authorization: Bearer <token>`. The UI keeps an entered token in memory only. Session history and the optional display-name profile use tab-local `sessionStorage`; no token is persisted in browser storage.

### `POST /api/v1/index`

```json
{
  "repo_path": ".",
  "github_url": null,
  "github_ref": null,
  "include_runbooks": true
}
```

`repo_path` is resolved relative to the process working directory and must fall under one of `TRACEPILOT_ALLOWED_REPO_ROOTS` (comma-separated; default `.`). Requests outside allowed roots are rejected with `403`.

If `github_url` is provided, it must be a public HTTPS GitHub repository URL such as `https://github.com/owner/repo` (optional trailing slash or `.git`; `www.github.com` is accepted and canonicalized). TracePilot shallow-clones `--depth 1 --single-branch --no-tags` with `GIT_TERMINAL_PROMPT=0` and a timeout into `TRACEPILOT_CLONED_REPOS_DIR` (default `./data/cloned_repos`), then indexes that managed clone instead of `repo_path`. If `github_ref` is supplied, it is validated and passed to `git clone --branch` to select a branch or tag. The managed clone directory is automatically included in the allowed repository roots. Credentials, ports, query strings, fragments, non-GitHub hosts, percent-encoded/traversal-like paths, extra path segments, invalid ref names, and other unsupported inputs are rejected. Clone failures return `422` with code `github_clone_error`.

### `POST /api/v1/diagnose`

```json
{
  "raw_log": "Traceback (most recent call last): ...",
  "stderr": null,
  "repo_path": ".",
  "github_url": null,
  "github_ref": null,
  "test_command": null,
  "verify_command": "pytest -q",
  "verify_in_sandbox": true,
  "repository": "owner/repo",
  "pr_number": 42,
  "post_comment": false
}
```

Provide a non-empty `raw_log` (or the legacy `log` field; do not send both with different content). `stderr`, `github_url`, `github_ref`, `test_command`, `verify_command`, `repository`, `pr_number`, and `issue_number` are optional. `verify_in_sandbox` requires `TRACEPILOT_SANDBOX_ENABLED=true`. Requests are validated and size-bounded; logs are capped by `TRACEPILOT_MAX_LOG_CHARS`.

When `github_url` is provided, TracePilot clones the repository into managed storage (using `github_ref` as the optional branch or tag) and overrides `repo_path` with that clone before diagnosis. Indexing runs before failure diagnosis; for a passing auto-captured command it is skipped. If the log is empty and `test_command` is provided, TracePilot runs the single-line command locally as an argv list (never through a shell) inside the resolved repository, with stdin disabled, a timeout of `TRACEPILOT_TEST_COMMAND_TIMEOUT_SECONDS` (default `120`), and captured stdout/stderr. A non-zero exit produces a captured failure log and continues into retrieval/LLM diagnosis. A zero exit returns HTTP `200` with `status: "healthy"`, `healthy: true`, a `command_result` (`status: "passed"`, exit code, command, duration, output summary, bounded stdout/stderr), the repository label, and a passed report — without requiring an LLM configuration. Invalid commands, missing executables, timeouts, or excluded repositories return `422` with code `test_command_error`. Auto-capture is intended only for trusted repositories and commands; unlike optional sandbox verification it does not run inside a container.

### `POST /api/v1/diagnose/stream`

Accepts the same JSON request body and authentication as `/api/v1/diagnose`, but responds with `text/event-stream`. It emits `stage` events (such as `cloning`, `indexing`, and orchestrator stages with elapsed time) followed by a terminal `result` event containing the full `DiagnosisResponse` payload or an `error` event with `detail` and `code`.

### `GET /healthz`

Returns service version and whether LLM, GitHub, sandbox, and API authentication are configured. It never returns secret values.

Errors use a consistent JSON envelope containing `detail`, a stable `code`, and the request ID. Every response includes `X-Request-Id`; an incoming valid `X-Request-Id` is echoed.

## Web UI

`tracepilot serve` serves the built React UI (`frontend/index.html`) at `/` together with local static assets. The page is self-hosted: no CDN scripts, remote fonts, or external assets are loaded, and the response includes a strict Content Security Policy (`default-src 'self'`, no `unsafe-eval`, no framing). To change the UI, edit `frontend-src/` and rebuild into `frontend/`:

```powershell
cd frontend-src
npm ci
npm run build
```

The UI opens on a developer landing screen, then transitions into a three-pane IDE-style console with a session history drawer, a line-numbered log editor, a pinned auto-capture/verification bar, an animated pipeline stepper, color-coded triage and sandbox badges, clickable retrieval citations, a React Diff Viewer unified diff with Copy/Download `.patch`, a Markdown report and remediation view with GitHub PR/issue posting, and an emerald healthy-run card when an auto-captured command passes.

## Docker and Docker Compose

Build the image:

```powershell
docker build -t tracepilot:latest .
```

The image runs as the non-root `tracepilot` user, serves on port `8000`, and includes the `[dev]` extra so sandbox verification commands such as `pytest` are available.

Run the API and UI with Compose:

```powershell
# Optional: point at a repository directory to mount read-only at /repos
$env:TRACEPILOT_REPO_PATH = "C:\path\to\repo"
docker compose up --build
```

Inside Compose, the repository is mounted read-only at `/repos` and `TRACEPILOT_ALLOWED_REPO_ROOTS` is `/repos`, so API/UI requests should use `repo_path: "/repos"` (or a subdirectory). `github_url` requests clone into `/app/data/cloned_repos` on the persistent `tracepilot_data` volume and are automatically allowed; auto-capture commands run in the service container against repositories available there. Because `/repos` is read-only, use a GitHub URL clone or a separate writable mount for test commands that write caches or files. The Compose app port defaults to `8000`; set `TRACEPILOT_HOST_PORT` to change it. LLM and GitHub values can be provided through Compose environment variables such as `LLM_API_KEY`, `LLM_BASE_URL`, `GITHUB_TOKEN`, and `TRACEPILOT_API_AUTH_TOKEN`.

### Sandbox verification

Docker sandbox verification is disabled by default. To use it:

1. Build the image: `docker build -t tracepilot:latest .`
2. Run TracePilot where a Docker daemon is reachable (typically the CLI or service on the host, not the default Compose container, which does not mount the Docker socket).
3. Enable it: set `TRACEPILOT_SANDBOX_ENABLED=true` and optionally `TRACEPILOT_SANDBOX_IMAGE=tracepilot:latest`.
4. Pass `--sandbox` (CLI) or `verify_in_sandbox: true` (API) along with a single-line `verify_command`.

For each verification, TracePilot archives the repository with bounded size/file limits, excluding `.git`, virtual environments, caches, `node_modules`, `data/chroma`, symlinks, and similar artifacts. It creates a fresh container with network disabled by default, `cap_drop: ALL` plus `CHOWN` for workspace preparation, `no-new-privileges`, a non-root user, memory/PID/CPU limits, and `timeout` around the verification command, then removes the container. Verification results distinguish `passed`, `failed`, `skipped`, and `error`.

This is defense-in-depth for a local container, not a hard multi-tenant security boundary. Only run TracePilot against repositories and verification commands you trust, and do not expose a Docker socket to untrusted users. If containerized API access to sandboxing is required, mount the Docker socket deliberately and understand the added risk.

## Evaluation Benchmark

The benchmark lives under `eval/`:

- `eval/dataset/cases.jsonl`: 30 labeled cases with the exact category balance below.
- `eval/dataset/fixtures/`: tiny self-contained fixture repository per case.
- `eval/dataset/distractors.py`: unrelated functions added to retrieval copies as distractors.
- `eval/run_benchmark.py`: dataset validation, runners, metrics, and CLI.

| Category | Cases | Root cause |
| --- | ---: | --- |
| Tensor shape mismatch | 6 | Feature/channel/layout dimensions disagree across pipeline stages |
| CUDA OOM | 5 | Unreduced evaluation graphs, retained predictions, allocator sizing, batch budget errors |
| Config/env | 6 | Missing/renamed environment variables, wrong defaults/URLs |
| Test assertion | 6 | Off-by-one/statistical/merge/assertion bugs |
| Linux permission/path | 5 | Wrong paths, permissions, quoting, missing output directories |
| Dependency/import | 2 | Missing or mismatched Python/module dependency |

Run modes:

```powershell
# Offline smoke check: deterministic parser + BM25 over fixture copies; no LLM or Docker
python eval\run_benchmark.py --mode smoke --output eval\results\smoke.json

# Live pipeline: real indexer, hybrid retriever, LLM orchestration; requires LLM_API_KEY
python eval\run_benchmark.py --mode live --output eval\results\live.json

# Live with optional Docker sandbox verification; builds require tracepilot:latest
python eval\run_benchmark.py --mode live --sandbox --output eval\results\live.json `
  --markdown-summary eval\results\live-summary.md
```

Options: `--dataset PATH`, `--limit N` (debugging only), `--no-runbooks`, `--output PATH`, and `--markdown-summary PATH` (write a README-ready Markdown summary table, suitable for `GITHUB_STEP_SUMMARY` and CI artifacts). Without `--output`, the full JSON is printed to stdout and the summary to stderr.

Metrics:

- **Recall@5**: fraction of expected files present among the top five retrieved code paths.
- **Root-Cause Accuracy**: expected category is correct and every root-cause term group is matched in the diagnosis text.
- **Category Accuracy**: predicted category equals the labeled category (also reported in JSON and `category_confusion`).
- **Verified Patch Pass@1**: passed verification cases divided by cases with a real `passed` or `failed` verification outcome. Cases with no verification, `skipped`, or `error` are reported as N/A and excluded from the denominator; a `PASSED` status also requires `ran=true`, `patch_applied=true`, and `exit_code=0`. If no case was verified, the metric is `null`/N/A, never `0` or a pass.
- **Latency P50/P95**: per-case latency in milliseconds (smoke: fixture copy + parse + BM25; live: diagnosis call). Total run duration is recorded separately.

Smoke mode always labels its output `"mode": "smoke"`, `"live_llm": false`, and includes a note that the numbers validate benchmark plumbing only and are not live LLM results. A local smoke baseline on Windows/Python 3.11.9 produced Recall@5 96.7%, Root-Cause Accuracy 56.7%, Category Accuracy 100%, Verified Patch Pass@1 N/A (0 verified / 30 not applicable), and roughly 26 ms P50 latency (44.9 ms P95); latency and accuracy vary by environment and code changes.

Live results require a valid LLM key and are not committed. In this workspace, live LLM and Docker sandbox runs were not executed because no credentials or Docker daemon were available; live plumbing and N/A semantics are covered with unit fakes, and Docker hardening/patch verification behavior is covered with a fake Docker client.

## Testing and Local Checks

```powershell
pytest -q
ruff check app tests cli eval
python eval\run_benchmark.py --mode smoke --output eval\results\smoke.json
cd frontend-src
npm ci
npm run build
```

The test suite covers configuration/schema validation, log parsing, retrieval, ingestion, public GitHub URL validation and managed shallow-cloning with fake git runners, local auto-capture command execution (including a real local subprocess), passing-command healthy responses and failed-command diagnosis, orchestrator/API clone, auto-capture, and error flows, patch validation, API auth/access control/error envelopes, CLI commands, guided UI serving/static assets/security headers, Docker sandbox behavior with a fake client, and the evaluation dataset/runner. Integration tests requiring a real embedding model, Docker, or external services are marked `integration` and skipped unless explicitly enabled.

## Configuration Reference

All settings are in `app/config.py` and documented in `.env.example`; the most important ones are:

| Variable | Default | Notes |
| --- | --- | --- |
| `LLM_API_KEY` / `TRACEPILOT_LLM_API_KEY` | unset | Required for diagnosis and live benchmark/API; never returned by `/healthz` |
| `LLM_BASE_URL` / `TRACEPILOT_LLM_BASE_URL` | unset | Optional OpenAI-compatible base URL |
| `LLM_MODEL` / `TRACEPILOT_LLM_MODEL` | `gpt-4o-mini` | Model name sent to the provider |
| `TRACEPILOT_ALLOWED_REPO_ROOTS` | `.` | Comma-separated roots; all repository paths must resolve inside one |
| `TRACEPILOT_CLONED_REPOS_DIR` | `./data/cloned_repos` | Managed shallow clones for `github_url`; automatically added to allowed roots |
| `TRACEPILOT_GITHUB_CLONE_TIMEOUT_SECONDS` | `120` | `git clone` timeout (`1`–`600`) |
| `TRACEPILOT_TEST_COMMAND_TIMEOUT_SECONDS` | `120` | Local auto-capture command timeout (`0.1`–`1800`) |
| `TRACEPILOT_API_AUTH_TOKEN` | unset | Optional bearer token for mutating API routes |
| `GITHUB_TOKEN` / `TRACEPILOT_GITHUB_TOKEN` | unset | Needed for GitHub PR/issue reports; optional `TRACEPILOT_GITHUB_API_URL` |
| `TRACEPILOT_CHROMA_DIR` | `./data/chroma` | Persistent ChromaDB directory |
| `TRACEPILOT_RUNBOOKS_DIR` | `./runbooks` | Markdown runbook directory |
| `TRACEPILOT_SANDBOX_ENABLED` | `false` | Enables Docker patch verification |
| `TRACEPILOT_SANDBOX_IMAGE` | `tracepilot:latest` | Image used for isolated verification |
| `TRACEPILOT_SANDBOX_TIMEOUT_SECONDS` | `120` | Verification timeout; container also enforces `timeout -k 5s` |
| `TRACEPILOT_SANDBOX_MEMORY_LIMIT` / `_PIDS_LIMIT` / `_NANO_CPUS` | `1g` / `128` / `1000000000` | Container resource limits |
| `TRACEPILOT_SANDBOX_NETWORK_DISABLED` | `true` | Disables container networking |

## GitHub Workflows

- **`.github/workflows/ci.yml`**: installs dependencies, runs Ruff, sets up Node and installs frontend dependencies with `npm ci`, builds the frontend with `npm run build`, runs `pytest`, runs the offline smoke benchmark, uploads the smoke result, builds the Docker image, and smoke-tests the container `/healthz` endpoint. Triggered on pushes to `main`, pull requests, and manual dispatch.
- **`.github/workflows/eval.yml`**: runs the offline smoke benchmark on relevant pull requests and supports manual `smoke`/`live` runs with optional `limit` and `sandbox` inputs. Live runs require repository secret `LLM_API_KEY` and read optional `LLM_BASE_URL` / `LLM_MODEL` secrets (falling back to repository variables, then `https://api.groq.com/openai/v1` and `openai/gpt-oss-120b`); `sandbox=true` builds `tracepilot:latest` first. Live runs write a Markdown summary table, append it to the job summary, and upload it alongside the JSON result as artifacts.
- **`.github/workflows/dogfood-diagnose.yml`**: after a failed `CI` push run on the trusted repository (or a manual dispatch with a failed run ID and optional PR number), downloads the failed logs, runs `tracepilot diagnose` against the default branch with `GITHUB_STEP_SUMMARY` output, optionally posts a PR comment, and uploads log/diagnosis artifacts. Fork PR code is not executed with secrets. Requires the same LLM secrets/variables; optional PR comments use the workflow token with `pull-requests: write`.

No workflow secrets are committed. Add `LLM_API_KEY` as a GitHub Actions secret; optionally add `LLM_BASE_URL` and `LLM_MODEL` secrets (repository variables remain supported), for example the Groq free-tier endpoint `https://api.groq.com/openai/v1` and model `openai/gpt-oss-120b`.

## Limitations and Security Notes

- TracePilot produces diagnostic reports and suggested patches; it does not push commits or modify the source repository.
- GitHub reporting currently supports PR and issue comments only (no commit statuses, checks, or PR reviews).
- API requests are synchronous; long diagnoses, GitHub clones, auto-capture commands, and sandbox runs hold the HTTP request until completion.
- Authentication is optional by default and consists of a single bearer token when configured. Put the service behind your own network boundary for shared deployments.
- Repository access is restricted to `TRACEPILOT_ALLOWED_REPO_ROOTS` plus the managed clone directory; never point allowed roots at untrusted or overly broad paths.
- `github_url` supports public GitHub repository root URLs only, shallow-clones into managed storage, and requires outbound HTTPS access to GitHub and `git` on PATH. An optional `github_ref` is validated and passed to `git clone --branch` to select a branch or tag. Private repositories and authentication are not supported. Live cloning from GitHub was not executed in this environment; validation and clone orchestration are covered with fakes.
- Auto-capture executes repository test commands directly on the host/process environment, without a shell and with a timeout, but without container isolation. Only run TracePilot with trusted repositories and commands, and protect mutating API routes with `TRACEPILOT_API_AUTH_TOKEN` in shared environments. Do not expose auto-capture to untrusted input.
- The Docker sandbox requires a locally available Docker daemon and the configured image. It was implemented and tested with a fake Docker client in this environment, but not validated against a live Docker daemon here.
- Live LLM behavior and live benchmark metrics require provider credentials and were not executed in this environment.
- One benchmark fixture uses a POSIX shell verification command (`sh` plus `mktemp`) that requires a Linux/POSIX environment; the sandbox image provides that environment.
