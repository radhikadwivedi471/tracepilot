"""Phase 5 tests for the 30-case benchmark dataset and evaluation runner."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import Settings
from app.ingestion.log_parser import LogParser
from app.schemas import SandboxResult, SandboxStatus, SourceType
from eval import run_benchmark as benchmark

DATASET_PATH = Path(__file__).resolve().parent.parent / "eval" / "dataset" / "cases.jsonl"
DISTRACTOR_PATH = DATASET_PATH.parent / "distractors.py"


def test_dataset_contains_30_balanced_valid_cases() -> None:
    cases = benchmark.load_dataset(DATASET_PATH)

    assert len(cases) == 30
    assert len({case.id for case in cases}) == 30
    assert Counter(case.category.value for case in cases) == {
        "tensor_shape_mismatch": 6,
        "cuda_oom": 5,
        "config_env": 6,
        "test_assertion": 6,
        "linux_permission_path": 5,
        "dependency": 2,
    }
    assert DISTRACTOR_PATH.is_file()

    parser = LogParser()
    for case in cases:
        assert case.log.strip()
        assert case.verify_command.strip()
        assert case.expected_files
        for expected in case.expected_files:
            assert (case.repo_dir / expected).is_file(), case.id
        hints = parser.parse(case.log).category_hints
        assert case.category in hints, f"{case.id} parser hints: {hints}"


def test_smoke_benchmark_is_offline_labeled_and_marks_verification_na() -> None:
    cases = benchmark.load_dataset(DATASET_PATH)
    result = benchmark.run_smoke(
        cases,
        dataset_path=DATASET_PATH,
        distractor_path=DISTRACTOR_PATH,
    )

    assert result["mode"] == "smoke"
    assert result["live_llm"] is False
    assert result["case_count"] == 30
    assert len(result["cases"]) == 30
    assert result["errors"] == []
    assert result["llm_model"] is None
    assert result["docker_sandbox_requested"] is False
    assert result["docker_sandbox_enabled"] is False
    assert "without an LLM or Docker" in result["notes"][0]

    metrics = result["metrics"]
    assert 0.0 <= metrics["recall_at_5"] <= 1.0
    assert 0.0 <= metrics["root_cause_accuracy"] <= 1.0
    assert metrics["verified_patch_pass_at_1"] is None
    assert metrics["verified_patch_passed_cases"] == 0
    assert metrics["verified_patch_attempted_cases"] == 0
    assert metrics["verified_patch_not_applicable_cases"] == 30
    assert metrics["latency_p50_ms"] >= 0
    assert metrics["latency_p95_ms"] >= metrics["latency_p50_ms"]
    assert all(case["verification_status"] == "not_run" for case in result["cases"])
    assert all(case["verified_patch_pass"] is None for case in result["cases"])
    assert all(case["error"] is None for case in result["cases"])
    assert result["category_confusion"]["tensor_shape_mismatch"]["tensor_shape_mismatch"] == 6


@pytest.mark.parametrize(
    ("verification", "expected_status", "expected_pass"),
    [
        (None, "not_run", None),
        (
            SandboxResult(status=SandboxStatus.SKIPPED, ran=False, reason="disabled"),
            "skipped",
            None,
        ),
        (
            SandboxResult(status=SandboxStatus.ERROR, ran=False, reason="docker down"),
            "error",
            None,
        ),
        (
            SandboxResult(
                status=SandboxStatus.PASSED,
                ran=True,
                patch_applied=True,
                exit_code=0,
            ),
            "passed",
            True,
        ),
        (
            SandboxResult(
                status=SandboxStatus.FAILED,
                ran=True,
                patch_applied=True,
                exit_code=1,
            ),
            "failed",
            False,
        ),
        (
            SandboxResult(
                status=SandboxStatus.FAILED,
                ran=False,
                patch_applied=False,
            ),
            "failed",
            False,
        ),
        (
            SandboxResult(status=SandboxStatus.PASSED, ran=False),
            "passed",
            False,
        ),
    ],
)
def test_evaluate_verification_never_treats_missing_verification_as_pass(
    verification: SandboxResult | None,
    expected_status: str,
    expected_pass: bool | None,
) -> None:
    assert benchmark.evaluate_verification(verification) == (
        expected_status,
        expected_pass,
    )


def test_compute_metrics_excludes_not_applicable_from_verified_pass_at_1() -> None:
    records: list[dict[str, Any]] = [
        {
            "category": "dependency",
            "predicted_category": "dependency",
            "category_correct": True,
            "recall_at_5": 1.0,
            "root_cause_correct": True,
            "verified_patch_pass": True,
            "latency_ms": 10.0,
        },
        {
            "category": "config_env",
            "predicted_category": "config_env",
            "category_correct": True,
            "recall_at_5": 0.0,
            "root_cause_correct": False,
            "verified_patch_pass": False,
            "latency_ms": 20.0,
        },
        {
            "category": "test_assertion",
            "predicted_category": None,
            "category_correct": False,
            "recall_at_5": 0.0,
            "root_cause_correct": False,
            "verified_patch_pass": None,
            "latency_ms": 30.0,
        },
    ]

    metrics = benchmark.compute_metrics(records)

    assert metrics["recall_at_5"] == 0.3333
    assert metrics["root_cause_accuracy"] == 0.3333
    assert metrics["verified_patch_pass_at_1"] == 0.5
    assert metrics["verified_patch_passed_cases"] == 1
    assert metrics["verified_patch_attempted_cases"] == 2
    assert metrics["verified_patch_not_applicable_cases"] == 1
    assert metrics["latency_p50_ms"] == 20.0
    assert metrics["latency_p95_ms"] == 29.0


def test_compute_metrics_all_not_applicable_is_na_not_zero() -> None:
    records = [
        {
            "category": "cuda_oom",
            "predicted_category": "cuda_oom",
            "category_correct": True,
            "recall_at_5": 1.0,
            "root_cause_correct": True,
            "verified_patch_pass": None,
            "latency_ms": 5.0,
        }
    ]
    metrics = benchmark.compute_metrics(records)
    assert metrics["verified_patch_pass_at_1"] is None
    assert metrics["verified_patch_attempted_cases"] == 0
    assert metrics["verified_patch_not_applicable_cases"] == 1


def test_main_smoke_writes_json_and_prints_labeled_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "results" / "smoke.json"

    exit_code = benchmark.main(
        ["--mode", "smoke", "--limit", "3", "--output", str(output)]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "TracePilot benchmark [SMOKE] - 3 cases" in captured.out
    assert "Smoke mode uses parser/BM25 heuristics only" in captured.out
    assert "Verified Patch Pass@1: N/A (0 verified, 3 not applicable)" in captured.out
    assert f"Wrote results to {output}" in captured.out
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["mode"] == "smoke"
    assert payload["live_llm"] is False
    assert payload["case_count"] == 3
    assert len(payload["cases"]) == 3
    assert payload["metrics"]["verified_patch_pass_at_1"] is None
    assert payload["cases"][0]["verified_patch_pass"] is None


def test_main_smoke_writes_markdown_summary_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "results" / "smoke.json"
    markdown_summary = tmp_path / "results" / "smoke-summary.md"

    exit_code = benchmark.main(
        [
            "--mode",
            "smoke",
            "--limit",
            "3",
            "--output",
            str(output),
            "--markdown-summary",
            str(markdown_summary),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "TracePilot benchmark [SMOKE] - 3 cases" in captured.out
    assert f"Wrote results to {output}" in captured.out
    assert json.loads(output.read_text(encoding="utf-8"))["mode"] == "smoke"

    lines = markdown_summary.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert lines[0] == (
        "| Mode | Model name | Sandbox enabled | Total Cases | Recall@5 | "
        "Category Accuracy | Root-Cause Accuracy | Verified Patch Pass@1 | "
        "P50 / P95 Latency (ms) |"
    )
    assert lines[1] == "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"
    cells = [cell.strip() for cell in lines[2].strip("|").split("|")]
    assert len(cells) == 9
    assert cells[:4] == ["smoke", "N/A", "No", "3"]
    assert all(re.fullmatch(r"\d+\.\d%", cell) for cell in cells[4:7])
    assert cells[7] == "N/A"
    assert re.fullmatch(r"\d+(?:\.\d+)? / \d+(?:\.\d+)?", cells[8])


def test_main_writes_markdown_summary_without_output_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markdown_summary = tmp_path / "nested" / "summary.md"

    exit_code = benchmark.main(
        [
            "--mode",
            "smoke",
            "--limit",
            "1",
            "--markdown-summary",
            str(markdown_summary),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["mode"] == "smoke"
    assert payload["case_count"] == 1
    assert markdown_summary.is_file()
    assert "| smoke | N/A | No | 1 |" in markdown_summary.read_text(encoding="utf-8")


def test_build_markdown_summary_formats_live_metrics_and_escapes_cells() -> None:
    result = {
        "mode": "live",
        "llm_model": "provider/model|variant",
        "docker_sandbox_enabled": True,
        "case_count": 30,
        "metrics": {
            "recall_at_5": 0.933,
            "category_accuracy": 1.0,
            "root_cause_accuracy": 0.567,
            "verified_patch_pass_at_1": 0.8,
            "latency_p50_ms": 120.5,
            "latency_p95_ms": 340.0,
        },
    }

    assert benchmark.build_markdown_summary(result) == (
        "| Mode | Model name | Sandbox enabled | Total Cases | Recall@5 | "
        "Category Accuracy | Root-Cause Accuracy | Verified Patch Pass@1 | "
        "P50 / P95 Latency (ms) |\n"
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |\n"
        "| live | provider/model\\|variant | Yes | 30 | 93.3% | 100.0% | "
        "56.7% | 80.0% | 120.5 / 340 |\n"
    )


def test_main_prints_json_to_stdout_when_no_output_file(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = benchmark.main(["--mode", "smoke", "--limit", "1"])

    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["mode"] == "smoke"
    assert payload["case_count"] == 1
    assert "TracePilot benchmark [SMOKE] - 1 cases" in captured.err


def test_main_rejects_non_positive_limit(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        benchmark.main(["--mode", "smoke", "--limit", "0"])

    assert exc_info.value.code == 2
    assert "--limit must be at least 1" in capsys.readouterr().err


def test_live_mode_fails_clearly_without_llm_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(
        _env_file=None,
        llm_api_key=None,
        llm_base_url=None,
        github_token=None,
        api_auth_token=None,
    )
    monkeypatch.setattr(benchmark, "get_settings", lambda: settings)

    exit_code = benchmark.main(["--mode", "live", "--limit", "1"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert "Live mode requires an LLM API key" in captured.err


def test_load_dataset_rejects_out_of_root_expected_file(tmp_path: Path) -> None:
    case = {
        "id": "bad_case",
        "category": "dependency",
        "repo_dir": "repo",
        "log": "ModuleNotFoundError: No module named 'wandb'",
        "expected_files": ["../secret.py"],
        "root_cause_terms": [["wandb"]],
        "verify_command": "python -c 'pass'",
    }
    (tmp_path / "repo").mkdir()
    dataset = tmp_path / "cases.jsonl"
    dataset.write_text(json.dumps(case) + "\n", encoding="utf-8")

    with pytest.raises(benchmark.BenchmarkError, match="repository-relative"):
        benchmark.load_dataset(dataset)


def test_live_runner_uses_real_plumbing_with_fakes_and_records_case_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cases = benchmark.load_dataset(DATASET_PATH)[:2]
    first_case = cases[0]
    index_calls: list[bool] = []

    class FakeIndexer:
        def __init__(self, settings: Settings) -> None:
            self.settings = settings
            self.embedder = object()

        def index_repository(
            self, repo_path: Path, *, include_runbooks: bool = True
        ) -> SimpleNamespace:
            index_calls.append(include_runbooks)
            assert repo_path.is_dir()
            return SimpleNamespace(files_indexed=1)

    class FakeRetriever:
        def __init__(self, settings: Settings, *, embedder: object) -> None:
            self.settings = settings
            self.embedder = embedder

    class FakeOrchestrator:
        def __init__(self, settings: Settings, *, retriever: object) -> None:
            self.settings = settings
            self.retriever = retriever
            self.calls = 0

        def diagnose(
            self, request: Any, *, request_id: str | None = None
        ) -> SimpleNamespace:
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("simulated provider outage")
            return SimpleNamespace(
                category=first_case.category,
                summary="Mismatched tensor shapes in encoder",
                root_cause="Input features use the wrong channel dimension.",
                explanation="The projection layer expects a different feature width.",
                references=[
                    SimpleNamespace(
                        source_type=SourceType.CODE,
                        path=first_case.expected_files[0],
                    )
                ],
                verification=SandboxResult(
                    status=SandboxStatus.PASSED,
                    ran=True,
                    patch_applied=True,
                    exit_code=0,
                ),
                patch="diff --git a/model.py b/model.py\n",
            )

    monkeypatch.setattr(benchmark, "RepoIndexer", FakeIndexer)
    monkeypatch.setattr(benchmark, "HybridRetriever", FakeRetriever)
    monkeypatch.setattr(benchmark, "DiagnosisOrchestrator", FakeOrchestrator)
    base_settings = Settings(
        _env_file=None,
        llm_api_key="test-key",
        llm_base_url=None,
        github_token=None,
        api_auth_token=None,
    )

    result = benchmark.run_live(
        cases,
        dataset_path=DATASET_PATH,
        distractor_path=DISTRACTOR_PATH,
        sandbox=True,
        base_settings=base_settings,
    )

    assert result["mode"] == "live"
    assert result["live_llm"] is True
    assert result["docker_sandbox_requested"] is True
    assert result["docker_sandbox_enabled"] is True
    assert result["case_count"] == 2
    assert result["errors"] == [cases[1].id]
    first, second = result["cases"]
    assert first["category_correct"] is True
    assert first["retrieved_files_top5"] == [first_case.expected_files[0]]
    assert first["recall_at_5"] == 1.0
    assert first["patch_present"] is True
    assert first["verification_status"] == "passed"
    assert first["verified_patch_pass"] is True
    assert second["verification_status"] == "not_run"
    assert second["verified_patch_pass"] is None
    assert "simulated provider outage" in second["error"]
    assert index_calls == [True, False]
    assert result["metrics"]["verified_patch_pass_at_1"] == 1.0
    assert result["metrics"]["verified_patch_attempted_cases"] == 1
    assert result["metrics"]["verified_patch_not_applicable_cases"] == 1
