"""Offline and live benchmark runner for the TracePilot diagnosis agent."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from rank_bm25 import BM25Okapi

from app import __version__
from app.agent.orchestrator import DiagnosisOrchestrator
from app.agent.prompts import build_retrieval_query
from app.config import Settings, get_settings
from app.ingestion.log_parser import LogParser
from app.ingestion.repo_indexer import RepoIndexer, repository_id
from app.rag.retriever import HybridRetriever, tokenize
from app.schemas import (
    DiagnosisRequest,
    FailureCategory,
    SandboxResult,
    SandboxStatus,
    SourceType,
)

DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "dataset" / "cases.jsonl"
TOP_K = 5
SMOKE_NOTE = (
    "Smoke mode uses deterministic log-parser and BM25 heuristics without an LLM or "
    "Docker. These numbers validate the benchmark plumbing and are not live LLM results."
)
_REQUIRED_CASE_KEYS = (
    "id",
    "category",
    "repo_dir",
    "log",
    "expected_files",
    "root_cause_terms",
    "verify_command",
)


class BenchmarkError(RuntimeError):
    """Raised when a benchmark input or configuration is invalid."""


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    """One labeled failure case loaded from the JSONL dataset."""

    id: str
    category: FailureCategory
    repo_dir: Path
    log: str
    expected_files: tuple[str, ...]
    root_cause_terms: tuple[tuple[str, ...], ...]
    verify_command: str


def load_dataset(path: Path | str = DEFAULT_DATASET_PATH) -> list[BenchmarkCase]:
    """Load and validate the JSONL benchmark dataset."""
    dataset_path = Path(path).expanduser().resolve()
    if not dataset_path.is_file():
        raise BenchmarkError(f"Dataset file does not exist: {dataset_path}")
    dataset_root = dataset_path.parent
    cases: list[BenchmarkCase] = []
    seen_ids: set[str] = set()
    try:
        with dataset_path.open("r", encoding="utf-8") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise BenchmarkError(
                        f"Invalid JSON on line {line_number} of {dataset_path}: {exc.msg}"
                    ) from exc
                if not isinstance(payload, dict):
                    raise BenchmarkError(
                        f"Case on line {line_number} must be a JSON object"
                    )
                case = _parse_case(payload, dataset_root, line_number)
                if case.id in seen_ids:
                    raise BenchmarkError(
                        f"Duplicate case id {case.id!r} on line {line_number}"
                    )
                seen_ids.add(case.id)
                cases.append(case)
    except OSError as exc:
        raise BenchmarkError(f"Unable to read dataset {dataset_path}: {exc}") from exc
    if not cases:
        raise BenchmarkError(f"Dataset {dataset_path} contains no cases")
    return cases


def _parse_case(
    payload: dict[str, Any], dataset_root: Path, line_number: int
) -> BenchmarkCase:
    missing = [key for key in _REQUIRED_CASE_KEYS if key not in payload]
    if missing:
        raise BenchmarkError(
            f"Case on line {line_number} is missing fields: {', '.join(missing)}"
        )

    case_id = payload["id"]
    if not isinstance(case_id, str) or not case_id.strip():
        raise BenchmarkError(f"Case on line {line_number} has an invalid id")

    category_raw = payload["category"]
    try:
        category = FailureCategory(category_raw)
    except (TypeError, ValueError) as exc:
        raise BenchmarkError(
            f"Case {case_id!r} has an unknown category: {category_raw!r}"
        ) from exc

    repo_raw = payload["repo_dir"]
    if not isinstance(repo_raw, str) or not repo_raw.strip():
        raise BenchmarkError(f"Case {case_id!r} has an invalid repo_dir")
    repo_dir = (dataset_root / repo_raw).resolve()
    if not repo_dir.is_relative_to(dataset_root):
        raise BenchmarkError(f"Case {case_id!r} repo_dir escapes the dataset directory")
    if not repo_dir.is_dir():
        raise BenchmarkError(f"Case {case_id!r} repo_dir does not exist: {repo_dir}")

    log = payload["log"]
    if not isinstance(log, str) or not log.strip():
        raise BenchmarkError(f"Case {case_id!r} has an empty log")

    verify_command = payload["verify_command"]
    if not isinstance(verify_command, str) or not verify_command.strip():
        raise BenchmarkError(f"Case {case_id!r} has an empty verify_command")

    expected_raw = payload["expected_files"]
    if not isinstance(expected_raw, list) or not expected_raw:
        raise BenchmarkError(f"Case {case_id!r} has no expected_files")
    expected_files: list[str] = []
    for value in expected_raw:
        if not isinstance(value, str) or not value.strip():
            raise BenchmarkError(f"Case {case_id!r} has an invalid expected file")
        relative = Path(value)
        if relative.is_absolute() or ".." in relative.parts:
            raise BenchmarkError(
                f"Case {case_id!r} expected file must be repository-relative: {value!r}"
            )
        if not (repo_dir / relative).is_file():
            raise BenchmarkError(
                f"Case {case_id!r} expected file does not exist: {value}"
            )
        expected_files.append(relative.as_posix())

    terms_raw = payload["root_cause_terms"]
    if not isinstance(terms_raw, list) or not terms_raw:
        raise BenchmarkError(f"Case {case_id!r} has no root_cause_terms")
    term_groups: list[tuple[str, ...]] = []
    for group in terms_raw:
        if not isinstance(group, list) or not group:
            raise BenchmarkError(
                f"Case {case_id!r} has an empty root-cause term group"
            )
        cleaned: list[str] = []
        for term in group:
            if not isinstance(term, str) or not term.strip():
                raise BenchmarkError(
                    f"Case {case_id!r} has an invalid root-cause term"
                )
            cleaned.append(term.strip())
        term_groups.append(tuple(cleaned))

    return BenchmarkCase(
        id=case_id.strip(),
        category=category,
        repo_dir=repo_dir,
        log=log,
        expected_files=tuple(expected_files),
        root_cause_terms=tuple(term_groups),
        verify_command=verify_command.strip(),
    )


def evaluate_verification(
    verification: SandboxResult | None,
) -> tuple[str, bool | None]:
    """Return (status, verified_pass), where None means not applicable, never a pass."""
    if verification is None:
        return "not_run", None
    status = verification.status.value
    if status in {SandboxStatus.SKIPPED.value, SandboxStatus.ERROR.value}:
        return status, None
    passed = (
        status == SandboxStatus.PASSED.value
        and verification.ran is True
        and verification.patch_applied is True
        and verification.exit_code == 0
    )
    return status, bool(passed)


def _percentile(values: Sequence[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        result = ordered[lower]
    else:
        fraction = rank - lower
        result = ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    return round(result, 2)


def _terms_match(text: str, groups: Sequence[Sequence[str]]) -> bool:
    lowered = text.casefold()
    return bool(groups) and all(
        any(term.casefold() in lowered for term in group) for group in groups
    )


def _recall(expected_files: Sequence[str], retrieved_paths: Sequence[str]) -> float:
    if not expected_files:
        return 0.0
    retrieved = set(retrieved_paths)
    found = sum(1 for path in expected_files if path in retrieved)
    return found / len(expected_files)


def compute_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate benchmark metrics, excluding N/A verification outcomes from Pass@1."""
    case_count = len(records)
    if case_count == 0:
        return {
            "recall_at_5": None,
            "root_cause_accuracy": None,
            "category_accuracy": None,
            "verified_patch_pass_at_1": None,
            "verified_patch_passed_cases": 0,
            "verified_patch_attempted_cases": 0,
            "verified_patch_not_applicable_cases": 0,
            "latency_p50_ms": None,
            "latency_p95_ms": None,
        }

    recall = sum(float(record.get("recall_at_5") or 0.0) for record in records)
    root_cause = sum(1 for record in records if record.get("root_cause_correct"))
    category = sum(1 for record in records if record.get("category_correct"))

    verification_values = [
        record["verified_patch_pass"]
        for record in records
        if record.get("verified_patch_pass") is not None
    ]
    attempted = len(verification_values)
    passed = sum(1 for value in verification_values if value is True)
    latencies = [
        float(record["latency_ms"])
        for record in records
        if record.get("latency_ms") is not None
    ]

    return {
        "recall_at_5": round(recall / case_count, 4),
        "root_cause_accuracy": round(root_cause / case_count, 4),
        "category_accuracy": round(category / case_count, 4),
        "verified_patch_pass_at_1": (
            round(passed / attempted, 4) if attempted else None
        ),
        "verified_patch_passed_cases": passed,
        "verified_patch_attempted_cases": attempted,
        "verified_patch_not_applicable_cases": case_count - attempted,
        "latency_p50_ms": _percentile(latencies, 50.0),
        "latency_p95_ms": _percentile(latencies, 95.0),
    }


def _category_confusion(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter[str]] = {}
    for record in records:
        expected = str(record.get("category") or "unknown")
        predicted = str(record.get("predicted_category") or "none")
        counts.setdefault(expected, Counter())[predicted] += 1
    return {
        expected: dict(sorted(predictions.items()))
        for expected, predictions in sorted(counts.items())
    }


def _build_result(
    *,
    mode: str,
    dataset_path: Path,
    records: list[dict[str, Any]],
    settings: Settings | None,
    sandbox_requested: bool,
    started_at: datetime,
    duration_seconds: float,
    notes: Sequence[str],
) -> dict[str, Any]:
    metrics = compute_metrics(records)
    errors = [str(record["id"]) for record in records if record.get("error")]
    return {
        "mode": mode,
        "live_llm": mode == "live",
        "dataset": str(dataset_path.expanduser().resolve()),
        "case_count": len(records),
        "started_at": started_at.isoformat(),
        "duration_seconds": round(duration_seconds, 3),
        "tracepilot_version": __version__,
        "llm_model": settings.llm_model if settings is not None else None,
        "docker_sandbox_requested": sandbox_requested,
        "docker_sandbox_enabled": bool(settings.sandbox_enabled) if settings else False,
        "notes": list(notes),
        "errors": errors,
        "metrics": metrics,
        "category_confusion": _category_confusion(records),
        "cases": records,
    }


def _copy_case_repo(
    case: BenchmarkCase, destination: Path, distractor_path: Path | None
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(case.repo_dir, destination)
    if distractor_path is None or not distractor_path.is_file():
        return
    target = destination / distractor_path.name
    if target.exists():
        target = destination / f"_distractor_{distractor_path.name}"
    shutil.copy2(distractor_path, target)


def _smoke_root_cause_text(parsed: Any) -> str:
    parts: list[str] = []
    parts.extend(parsed.exceptions)
    parts.extend(parsed.error_lines)
    parts.extend(parsed.cuda_oom_details)
    parts.extend(parsed.shape_mismatch_details)
    parts.extend(f"missing module {module}" for module in parsed.missing_modules)
    parts.extend(
        f"missing environment variable {variable}"
        for variable in parsed.missing_env_vars
    )
    parts.extend(hint.value.replace("_", " ") for hint in parsed.category_hints)
    return "\n".join(parts)


def _smoke_retrieved_paths(
    indexer: RepoIndexer, repo_path: Path, parsed: Any
) -> list[str]:
    try:
        chunks = indexer.collect_repository_chunks(
            repo_path, repository_id(repo_path)
        )
        if not chunks:
            return []
        tokenized_documents = [tokenize(chunk.content) for chunk in chunks]
        if not any(tokenized_documents):
            return []
        bm25 = BM25Okapi(tokenized_documents)
        scores = bm25.get_scores(tokenize(build_retrieval_query(parsed)))
        ranked = sorted(
            zip(chunks, scores, strict=True),
            key=lambda item: (-float(item[1]), item[0].chunk_id),
        )
        return [chunk.metadata.path for chunk, _ in ranked[:TOP_K]]
    except Exception:
        return []


def _top_code_paths(references: Sequence[Any]) -> list[str]:
    paths: list[str] = []
    for reference in references:
        if reference.source_type != SourceType.CODE:
            continue
        paths.append(reference.path)
        if len(paths) >= TOP_K:
            break
    return paths


def _smoke_settings(workspace: Path) -> Settings:
    return Settings(
        _env_file=None,
        llm_api_key=None,
        llm_base_url=None,
        github_token=None,
        api_auth_token=None,
        allowed_repo_roots=str(workspace),
        chroma_dir=workspace / "chroma",
        runbooks_dir=Path.cwd() / "runbooks",
    )


def run_smoke(
    cases: Sequence[BenchmarkCase],
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    distractor_path: Path | None = None,
) -> dict[str, Any]:
    """Run the deterministic parser/BM25 plumbing check without an LLM or Docker."""
    started_at = datetime.now(UTC)
    run_started = time.perf_counter()
    records: list[dict[str, Any]] = []
    with TemporaryDirectory(prefix="tracepilot-eval-smoke-") as workspace_raw:
        workspace = Path(workspace_raw)
        settings = _smoke_settings(workspace)
        indexer = RepoIndexer(settings)
        parser = LogParser()
        for case in cases:
            case_started = time.perf_counter()
            repo_path = workspace / case.id / "repo"
            _copy_case_repo(case, repo_path, distractor_path)
            parsed = parser.parse(case.log)
            predicted = (
                parsed.category_hints[0]
                if parsed.category_hints
                else FailureCategory.UNKNOWN
            )
            retrieved_paths = _smoke_retrieved_paths(indexer, repo_path, parsed)
            category_correct = predicted == case.category
            root_cause_correct = category_correct and _terms_match(
                _smoke_root_cause_text(parsed), case.root_cause_terms
            )
            records.append(
                {
                    "id": case.id,
                    "category": case.category.value,
                    "predicted_category": predicted.value,
                    "category_correct": category_correct,
                    "expected_files": list(case.expected_files),
                    "retrieved_files_top5": retrieved_paths,
                    "recall_at_5": _recall(case.expected_files, retrieved_paths),
                    "root_cause_correct": root_cause_correct,
                    "latency_ms": round((time.perf_counter() - case_started) * 1000, 2),
                    "patch_present": False,
                    "verification_status": "not_run",
                    "verified_patch_pass": None,
                    "error": None,
                }
            )
    return _build_result(
        mode="smoke",
        dataset_path=dataset_path,
        records=records,
        settings=None,
        sandbox_requested=False,
        started_at=started_at,
        duration_seconds=time.perf_counter() - run_started,
        notes=[SMOKE_NOTE],
    )


def _eval_settings(base: Settings, workspace: Path, sandbox: bool) -> Settings:
    return base.model_copy(
        update={
            "allowed_repo_roots": str(workspace),
            "chroma_dir": workspace / "chroma",
            "runbooks_dir": base.resolved_runbooks_dir(),
            "sandbox_enabled": sandbox,
        }
    )


def run_live(
    cases: Sequence[BenchmarkCase],
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    distractor_path: Path | None = None,
    sandbox: bool = False,
    include_runbooks: bool = True,
    base_settings: Settings | None = None,
) -> dict[str, Any]:
    """Run the real diagnosis pipeline with a configured LLM and optional Docker sandbox."""
    base = base_settings or get_settings()
    if not base.llm_configured:
        raise BenchmarkError(
            "Live mode requires an LLM API key. Set LLM_API_KEY (and optionally "
            "LLM_BASE_URL / LLM_MODEL) before running --mode live."
        )
    started_at = datetime.now(UTC)
    run_started = time.perf_counter()
    records: list[dict[str, Any]] = []
    notes = [
        "Verification outcomes that are missing, skipped, or errored are reported as N/A, "
        "never as passes."
    ]
    if not sandbox:
        notes.append(
            "Docker sandbox verification was not requested; Verified Patch Pass@1 is N/A."
        )
    with TemporaryDirectory(prefix="tracepilot-eval-live-") as workspace_raw:
        workspace = Path(workspace_raw)
        settings = _eval_settings(base, workspace, sandbox)
        indexer = RepoIndexer(settings)
        retriever = HybridRetriever(settings, embedder=indexer.embedder)
        orchestrator = DiagnosisOrchestrator(settings, retriever=retriever)
        runbooks_indexed = False
        for case in cases:
            case_started = time.perf_counter()
            repo_path = workspace / case.id / "repo"
            _copy_case_repo(case, repo_path, distractor_path)
            try:
                indexer.index_repository(
                    repo_path,
                    include_runbooks=include_runbooks and not runbooks_indexed,
                )
                if include_runbooks:
                    runbooks_indexed = True
                diagnosis_started = time.perf_counter()
                response = orchestrator.diagnose(
                    DiagnosisRequest(
                        log=case.log,
                        repo_path=str(repo_path),
                        verify_command=case.verify_command,
                        verify_in_sandbox=sandbox,
                        post_comment=False,
                    ),
                    request_id=f"eval-{case.id}",
                )
                latency_ms = round(
                    (time.perf_counter() - diagnosis_started) * 1000, 2
                )
                retrieved_paths = _top_code_paths(response.references)
                category_correct = response.category == case.category
                root_cause_text = "\n".join(
                    [
                        response.summary,
                        response.root_cause,
                        response.explanation,
                    ]
                )
                verification_status, verified_pass = evaluate_verification(
                    response.verification
                )
                records.append(
                    {
                        "id": case.id,
                        "category": case.category.value,
                        "predicted_category": response.category.value,
                        "category_correct": category_correct,
                        "expected_files": list(case.expected_files),
                        "retrieved_files_top5": retrieved_paths,
                        "recall_at_5": _recall(case.expected_files, retrieved_paths),
                        "root_cause_correct": category_correct
                        and _terms_match(root_cause_text, case.root_cause_terms),
                        "latency_ms": latency_ms,
                        "patch_present": bool(response.patch),
                        "verification_status": verification_status,
                        "verified_patch_pass": verified_pass,
                        "error": None,
                    }
                )
            except Exception as exc:
                records.append(
                    {
                        "id": case.id,
                        "category": case.category.value,
                        "predicted_category": None,
                        "category_correct": False,
                        "expected_files": list(case.expected_files),
                        "retrieved_files_top5": [],
                        "recall_at_5": 0.0,
                        "root_cause_correct": False,
                        "latency_ms": round(
                            (time.perf_counter() - case_started) * 1000, 2
                        ),
                        "patch_present": False,
                        "verification_status": "not_run",
                        "verified_patch_pass": None,
                        "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                    }
                )
    return _build_result(
        mode="live",
        dataset_path=dataset_path,
        records=records,
        settings=settings,
        sandbox_requested=sandbox,
        started_at=started_at,
        duration_seconds=time.perf_counter() - run_started,
        notes=notes,
    )


def _format_ratio(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.1f}%"


def _markdown_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _format_latency_ms(value: Any) -> str:
    if value is None:
        return "N/A"
    numeric = float(value)
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.2f}".rstrip("0").rstrip(".")


def build_markdown_summary(result: Mapping[str, Any]) -> str:
    """Render a README-ready Markdown summary table for a benchmark result."""
    metrics = result.get("metrics") or {}
    headers = (
        "Mode",
        "Model name",
        "Sandbox enabled",
        "Total Cases",
        "Recall@5",
        "Category Accuracy",
        "Root-Cause Accuracy",
        "Verified Patch Pass@1",
        "P50 / P95 Latency (ms)",
    )
    alignments = (
        "---",
        "---",
        "---",
        "---:",
        "---:",
        "---:",
        "---:",
        "---:",
        "---:",
    )
    case_count = result.get("case_count")
    row = (
        str(result.get("mode") or "N/A").lower(),
        result.get("llm_model") or "N/A",
        "Yes" if result.get("docker_sandbox_enabled") else "No",
        case_count if case_count is not None else "N/A",
        _format_ratio(metrics.get("recall_at_5")),
        _format_ratio(metrics.get("category_accuracy")),
        _format_ratio(metrics.get("root_cause_accuracy")),
        _format_ratio(metrics.get("verified_patch_pass_at_1")),
        (
            f"{_format_latency_ms(metrics.get('latency_p50_ms'))} / "
            f"{_format_latency_ms(metrics.get('latency_p95_ms'))}"
        ),
    )
    return "\n".join(
        (
            f"| {' | '.join(headers)} |",
            f"| {' | '.join(alignments)} |",
            f"| {' | '.join(_markdown_cell(value) for value in row)} |",
        )
    ) + "\n"


def _print_summary(
    result: dict[str, Any], output_path: Path | None, *, stream: Any = None
) -> None:
    target = sys.stdout if stream is None else stream
    metrics = result["metrics"]
    mode = str(result["mode"]).upper()
    target.write(f"TracePilot benchmark [{mode}] - {result['case_count']} cases\n")
    if result["mode"] == "smoke":
        target.write(
            "Smoke mode uses parser/BM25 heuristics only; no LLM or Docker was used.\n"
        )
    target.write(f"Recall@5: {_format_ratio(metrics['recall_at_5'])}\n")
    target.write(
        f"Root-Cause Accuracy: {_format_ratio(metrics['root_cause_accuracy'])}\n"
    )
    pass_rate = metrics["verified_patch_pass_at_1"]
    if pass_rate is None:
        target.write(
            "Verified Patch Pass@1: N/A "
            f"({metrics['verified_patch_attempted_cases']} verified, "
            f"{metrics['verified_patch_not_applicable_cases']} not applicable)\n"
        )
    else:
        target.write(
            "Verified Patch Pass@1: "
            f"{_format_ratio(pass_rate)} "
            f"({metrics['verified_patch_passed_cases']}/"
            f"{metrics['verified_patch_attempted_cases']} verified)\n"
        )
    target.write(
        "Latency P50/P95: "
        f"{metrics['latency_p50_ms'] if metrics['latency_p50_ms'] is not None else 'N/A'} / "
        f"{metrics['latency_p95_ms'] if metrics['latency_p95_ms'] is not None else 'N/A'} ms\n"
    )
    if result["errors"]:
        target.write(f"Case errors: {len(result['errors'])} (see JSON)\n")
    if output_path is not None:
        target.write(f"Wrote results to {output_path}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the TracePilot failure-diagnosis benchmark."
    )
    parser.add_argument(
        "--mode",
        choices=("smoke", "live"),
        default="smoke",
        help="smoke = offline parser/BM25 plumbing check; live = real LLM pipeline.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to the JSONL benchmark dataset.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write the full JSON result to this path.",
    )
    parser.add_argument(
        "--markdown-summary",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "Write a README-ready Markdown summary table to this path "
            "(suitable for GITHUB_STEP_SUMMARY or artifact upload)."
        ),
    )
    sandbox_group = parser.add_mutually_exclusive_group()
    sandbox_group.add_argument(
        "--sandbox",
        dest="sandbox",
        action="store_true",
        help="Enable Docker sandbox verification in live mode.",
    )
    sandbox_group.add_argument(
        "--no-sandbox",
        dest="sandbox",
        action="store_false",
        help="Disable Docker sandbox verification in live mode (default).",
    )
    parser.set_defaults(sandbox=False)
    parser.add_argument(
        "--no-runbooks",
        action="store_true",
        help="Do not index the global runbooks during live mode.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only run the first N cases (debugging only).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    try:
        cases = load_dataset(args.dataset)
    except BenchmarkError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if args.limit is not None:
        cases = cases[: args.limit]
    distractor_path = args.dataset.expanduser().resolve().parent / "distractors.py"
    try:
        if args.mode == "smoke":
            result = run_smoke(
                cases,
                dataset_path=args.dataset,
                distractor_path=distractor_path,
            )
        else:
            result = run_live(
                cases,
                dataset_path=args.dataset,
                distractor_path=distractor_path,
                sandbox=bool(args.sandbox),
                include_runbooks=not args.no_runbooks,
            )
    except BenchmarkError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(result, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            print(f"Error: unable to write results: {exc}", file=sys.stderr)
            return 2

    if args.markdown_summary is not None:
        try:
            args.markdown_summary.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_summary.write_text(
                build_markdown_summary(result), encoding="utf-8"
            )
        except OSError as exc:
            print(
                f"Error: unable to write Markdown summary: {exc}", file=sys.stderr
            )
            return 2

    if args.output is not None:
        _print_summary(result, args.output)
    else:
        _print_summary(result, None, stream=sys.stderr)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
