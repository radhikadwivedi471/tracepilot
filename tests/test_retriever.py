"""Tests for repository indexing and Hybrid RAG retrieval."""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

import pytest

from app.config import Settings
from app.errors import RepositoryIndexError
from app.ingestion.repo_indexer import (
    RUNBOOK_REPO_ID,
    RepoIndexer,
    get_chroma_client,
    get_collection,
    repository_id,
)
from app.rag import retriever as retriever_module
from app.rag.embeddings import SentenceTransformerEmbedder
from app.rag.retriever import HybridRetriever, tokenize
from app.schemas import FailureCategory, SourceType


class HashEmbedder:
    """Deterministic lightweight embedder for offline tests."""

    def __init__(self, dimensions: int = 32) -> None:
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in tokenize(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = digest[0] % self.dimensions
            vector[index] += 1.0 if digest[1] % 2 else -1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class RuleEmbedder:
    """Embedder with explicit document rules and one query vector."""

    def __init__(
        self,
        document_rules: list[tuple[str, list[float]]],
        query_vector: list[float],
        *,
        default_document: list[float] | None = None,
        fail_query: bool = False,
    ) -> None:
        self.document_rules = document_rules
        self.query_vector = query_vector
        self.default_document = default_document or [0.0, 1.0]
        self.fail_query = fail_query

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = self.default_document
            for marker, rule_vector in self.document_rules:
                if marker in text:
                    vector = rule_vector
                    break
            vectors.append(list(vector))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        if self.fail_query:
            raise RuntimeError("embedding service unavailable")
        return list(self.query_vector)


class FailingEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding service offline")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embedding service offline")


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": None,
        "llm_base_url": None,
        "github_token": None,
        "api_auth_token": None,
        "allowed_repo_roots": str(tmp_path),
        "chroma_dir": tmp_path / "chroma",
        "runbooks_dir": tmp_path / "runbooks",
        "chunk_size_lines": 8,
        "chunk_overlap_lines": 2,
        "code_top_k": 5,
        "runbook_top_k": 2,
        "candidate_pool_size": 20,
        "rrf_k": 60,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def write_file(root: Path, relative: str, content: str | bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def test_tokenize_splits_snake_case_camel_case_and_identifiers() -> None:
    tokens = tokenize("RuntimeError tensor_shape_mismatch LayerNorm mat1 x2")

    assert "runtimeerror" in tokens
    assert "runtime" in tokens
    assert "error" in tokens
    assert "tensor_shape_mismatch" in tokens
    assert "tensor" in tokens
    assert "shape" in tokens
    assert "mismatch" in tokens
    assert "layernorm" in tokens
    assert "layer" in tokens
    assert "norm" in tokens
    assert "mat1" in tokens
    assert "mat" in tokens
    assert "x2" in tokens
    assert "x" in tokens


def test_ast_chunking_extracts_classes_methods_functions_and_module_code(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    source = "\n".join(
        [
            "import torch",
            "",
            "class Model(torch.nn.Module):",
            '    """Tiny model."""',
            "    def __init__(self, dim: int) -> None:",
            "        super().__init__()",
            "        self.linear = torch.nn.Linear(128, 64)",
            "",
            "    def forward(self, x):",
            "        return self.linear(x)",
            "",
            "def build_model(dim: int):",
            "    return Model(dim)",
            "",
            'if __name__ == "__main__":',
            "    model = build_model(128)",
        ]
    )
    write_file(repo, "pkg/model.py", source)
    settings = make_settings(tmp_path, chunk_size_lines=5, chunk_overlap_lines=2)
    indexer = RepoIndexer(settings, HashEmbedder())
    repo_id = repository_id(repo)

    chunks = indexer.collect_repository_chunks(repo, repo_id)
    by_symbol = {chunk.metadata.symbol: chunk for chunk in chunks if chunk.metadata.symbol}
    module_chunks = [chunk for chunk in chunks if chunk.metadata.kind == "module"]

    assert set(by_symbol) == {"Model", "Model.__init__", "Model.forward", "build_model"}

    class_chunk = by_symbol["Model"]
    assert class_chunk.metadata.path == "pkg/model.py"
    assert class_chunk.metadata.kind == "class"
    assert (class_chunk.metadata.start_line, class_chunk.metadata.end_line) == (3, 4)
    assert "Tiny model" in class_chunk.content

    init_chunk = by_symbol["Model.__init__"]
    assert init_chunk.metadata.kind == "method"
    assert (init_chunk.metadata.start_line, init_chunk.metadata.end_line) == (5, 7)
    assert "torch.nn.Linear(128, 64)" in init_chunk.content

    forward_chunk = by_symbol["Model.forward"]
    assert forward_chunk.metadata.kind == "method"
    assert (forward_chunk.metadata.start_line, forward_chunk.metadata.end_line) == (9, 10)
    assert forward_chunk.metadata.language == "python"
    assert forward_chunk.metadata.source_type == SourceType.CODE
    assert forward_chunk.metadata.repo_id == repo_id
    assert len(forward_chunk.metadata.content_hash) == 64
    assert len(forward_chunk.chunk_id) == 64

    build_chunk = by_symbol["build_model"]
    assert build_chunk.metadata.kind == "function"
    assert (build_chunk.metadata.start_line, build_chunk.metadata.end_line) == (12, 13)

    assert len(module_chunks) == 2
    header_chunk = module_chunks[0]
    assert header_chunk.metadata.symbol == ""
    assert (header_chunk.metadata.start_line, header_chunk.metadata.end_line) == (1, 1)
    assert "import torch" in header_chunk.content
    main_chunk = module_chunks[1]
    assert main_chunk.metadata.symbol == ""
    assert (main_chunk.metadata.start_line, main_chunk.metadata.end_line) == (15, 16)
    assert "build_model(128)" in main_chunk.content
    assert all("import torch" not in chunk.content for chunk in chunks if chunk is not header_chunk)


def test_ast_chunking_keeps_fitting_class_and_async_function_intact(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    source = "\n".join(
        [
            '"""Module docstring."""',
            "import os",
            "import torch",
            "",
            "GLOBAL_STEPS = 4",
            "",
            "class Trainer:",
            '    """Handles one training loop."""',
            "",
            "    def train(self):",
            "        return os.getcwd()",
            "",
            "    async def evaluate(self, batch):",
            "        return batch",
            "",
            "async def build_trainer():",
            "    return Trainer()",
        ]
    )
    write_file(repo, "pkg/trainer.py", source)
    settings = make_settings(tmp_path, chunk_size_lines=20, chunk_overlap_lines=4)
    indexer = RepoIndexer(settings, HashEmbedder())

    chunks = indexer.collect_repository_chunks(repo, repository_id(repo))
    by_symbol = {chunk.metadata.symbol: chunk for chunk in chunks if chunk.metadata.symbol}
    module_chunks = [chunk for chunk in chunks if chunk.metadata.kind == "module"]

    assert set(by_symbol) == {"Trainer", "build_trainer"}
    trainer = by_symbol["Trainer"]
    assert trainer.metadata.kind == "class"
    assert (trainer.metadata.start_line, trainer.metadata.end_line) == (7, 14)
    assert "def train(self):" in trainer.content
    assert "async def evaluate(self, batch):" in trainer.content
    assert "GLOBAL_STEPS = 4" not in trainer.content

    async_function = by_symbol["build_trainer"]
    assert async_function.metadata.kind == "function"
    assert (async_function.metadata.start_line, async_function.metadata.end_line) == (16, 17)
    assert async_function.content.startswith("async def build_trainer")

    assert len(module_chunks) == 1
    header = module_chunks[0]
    assert (header.metadata.start_line, header.metadata.end_line) == (1, 5)
    assert "Module docstring" in header.content
    assert "import os" in header.content
    assert "import torch" in header.content
    assert "GLOBAL_STEPS = 4" in header.content


def test_ast_chunking_splits_oversized_function_within_line_budget(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    body = [f"    value_{index} = {index}" for index in range(1, 13)]
    source = "\n".join(["def long_running():", *body, "    return value_12"])
    write_file(repo, "long.py", source)
    settings = make_settings(tmp_path, chunk_size_lines=6, chunk_overlap_lines=2)
    indexer = RepoIndexer(settings, HashEmbedder())

    chunks = indexer.collect_repository_chunks(repo, repository_id(repo))

    long_chunks = [chunk for chunk in chunks if chunk.metadata.symbol == "long_running"]
    assert len(long_chunks) >= 3
    assert all(chunk.metadata.kind == "function" for chunk in long_chunks)
    assert all(
        chunk.metadata.end_line - chunk.metadata.start_line + 1 <= 6
        for chunk in long_chunks
    )
    assert long_chunks[0].metadata.start_line == 1
    assert long_chunks[-1].metadata.end_line == 14
    assert all(chunk.metadata.path == "long.py" for chunk in long_chunks)


def test_decorated_function_chunk_includes_decorator_line(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    source = "\n".join(
        [
            "def deco(fn):",
            "    return fn",
            "",
            "@deco",
            "def decorated(x):",
            "    return x + 1",
        ]
    )
    write_file(repo, "decorators.py", source)
    settings = make_settings(tmp_path)
    indexer = RepoIndexer(settings, HashEmbedder())

    chunks = indexer.collect_repository_chunks(repo, repository_id(repo))
    decorated = next(chunk for chunk in chunks if chunk.metadata.symbol == "decorated")

    assert (decorated.metadata.start_line, decorated.metadata.end_line) == (4, 6)
    assert decorated.content.startswith("@deco")
    assert "return x + 1" in decorated.content


def test_syntax_error_python_falls_back_to_overlapping_line_windows(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    source = "\n".join(["def broken(:"] + [f"line_{index} = {index}" for index in range(2, 16)])
    write_file(repo, "broken.py", source)
    settings = make_settings(tmp_path, chunk_size_lines=8, chunk_overlap_lines=2)
    indexer = RepoIndexer(settings, HashEmbedder())

    chunks = indexer.collect_repository_chunks(repo, repository_id(repo))

    assert len(chunks) >= 2
    assert all(chunk.metadata.kind == "window" for chunk in chunks)
    assert all(chunk.metadata.symbol == "" for chunk in chunks)
    assert all(chunk.metadata.language == "python" for chunk in chunks)
    assert chunks[0].metadata.start_line == 1
    assert chunks[0].metadata.end_line == 8
    assert chunks[1].metadata.start_line == 7
    assert chunks[-1].metadata.end_line == 15
    assert chunks[0].metadata.end_line >= chunks[1].metadata.start_line


def test_non_python_line_windows_and_exclusions(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "config.yaml", "\n".join(f"key_{i}: value_{i}" for i in range(1, 11)))
    write_file(repo, "Dockerfile", "\n".join(f"RUN echo step-{i}" for i in range(1, 8)))
    write_file(repo, "README.md", "\n".join(f"# Section {i}\ntext {i}" for i in range(1, 6)))
    write_file(repo, "requirements.txt", "torch>=2.0\npytest>=8\n")
    write_file(repo, ".github/workflows/ci.yml", "name: CI\non: [push]\njobs: {}\n")
    write_file(repo, "src/app.py", "VALUE = 1\n")
    write_file(repo, ".env", "SECRET=should_not_be_indexed\n")
    write_file(repo, ".env.production", "SECRET=should_not_be_indexed\n")
    write_file(repo, "node_modules/pkg/index.py", "def ignored():\n    pass\n")
    write_file(repo, ".venv/lib/site.py", "def ignored():\n    pass\n")
    write_file(repo, ".git/config", "[core]\n")
    write_file(repo, "binary.py", b"abc\x00def")
    write_file(repo, "image.png", b"not indexable")
    write_file(repo, "huge.py", "x = 1\n" * 300)
    settings = make_settings(
        tmp_path,
        chunk_size_lines=5,
        chunk_overlap_lines=2,
        max_index_file_bytes=1024,
    )
    indexer = RepoIndexer(settings, HashEmbedder())

    chunks = indexer.collect_repository_chunks(repo, repository_id(repo))
    paths = {chunk.metadata.path for chunk in chunks}

    assert paths == {
        "config.yaml",
        "Dockerfile",
        "README.md",
        "requirements.txt",
        ".github/workflows/ci.yml",
        "src/app.py",
    }
    yaml_chunks = [chunk for chunk in chunks if chunk.metadata.path == "config.yaml"]
    assert len(yaml_chunks) >= 2
    assert all(chunk.metadata.kind == "window" for chunk in yaml_chunks)
    assert all(chunk.metadata.language == "yaml" for chunk in yaml_chunks)
    assert yaml_chunks[0].metadata.start_line == 1
    assert yaml_chunks[0].metadata.end_line == 5
    assert yaml_chunks[1].metadata.start_line == 4

    docker_chunks = [chunk for chunk in chunks if chunk.metadata.path == "Dockerfile"]
    assert docker_chunks
    assert all(chunk.metadata.language == "dockerfile" for chunk in docker_chunks)

    readme_chunks = [chunk for chunk in chunks if chunk.metadata.path == "README.md"]
    assert all(chunk.metadata.language == "markdown" for chunk in readme_chunks)
    assert readme_chunks[0].content.startswith("# Section 1")

    app_chunk = next(chunk for chunk in chunks if chunk.metadata.path == "src/app.py")
    assert app_chunk.content == "VALUE = 1"
    assert app_chunk.metadata.kind == "module"


def test_index_idempotent_reindex_prunes_stale_chunks_and_persists(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    module = write_file(repo, "module.py", "def old_func(x):\n    return x + 1\n")
    settings = make_settings(tmp_path, chunk_size_lines=20, chunk_overlap_lines=4)
    embedder = HashEmbedder()
    indexer = RepoIndexer(settings, embedder)
    repo_id = repository_id(repo)

    first = indexer.index_repository(repo, include_runbooks=False)
    second = indexer.index_repository(repo, include_runbooks=False)

    assert first.repo_id == repo_id
    assert first.files_indexed == 1
    assert first.code_chunks == 1
    assert first.removed_chunks == 0
    assert second.code_chunks == 1
    assert second.removed_chunks == 0

    collection = get_collection(
        get_chroma_client(settings.resolved_chroma_dir()), settings.chroma_code_collection
    )
    assert collection.count() == 1

    module.write_text("def new_func(x):\n    return x + 2\n", encoding="utf-8")
    third = indexer.index_repository(repo, include_runbooks=False)

    assert third.code_chunks == 1
    assert third.removed_chunks == 1
    assert collection.count() == 1

    fresh_retriever = HybridRetriever(settings, HashEmbedder())
    results = fresh_retriever.search("new_func", repo_id, runbook_top_k=0)

    assert results
    assert results[0].metadata.path == "module.py"
    assert results[0].metadata.symbol == "new_func"
    assert "return x + 2" in results[0].content
    assert all("old_func" not in chunk.content for chunk in results)


def test_index_empty_repository_returns_zero_counts(tmp_path: Path) -> None:
    repo = tmp_path / "empty"
    repo.mkdir()
    settings = make_settings(tmp_path)
    indexer = RepoIndexer(settings, HashEmbedder())

    response = indexer.index_repository(repo, include_runbooks=False)

    assert response.files_indexed == 0
    assert response.code_chunks == 0
    assert response.removed_chunks == 0
    assert HybridRetriever(settings, HashEmbedder()).search("anything", response.repo_id) == []


def test_indexing_embedding_failure_raises_index_error(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "app.py", "def run():\n    return 1\n")
    settings = make_settings(tmp_path)
    indexer = RepoIndexer(settings, FailingEmbedder())

    with pytest.raises(RepositoryIndexError, match="Embedding failed"):
        indexer.index_repository(repo, include_runbooks=False)


def test_rrf_fuses_dense_and_lexical_rankings(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "both.py", "sharedtoken PRIMARY_DENSE\n")
    write_file(repo, "lexical.py", "sharedtoken lexical filler words\n")
    write_file(repo, "dense.py", "PRIMARY_DENSE only\n")
    write_file(repo, "filler_a.py", "unrelated zeta alpha\n")
    write_file(repo, "filler_b.py", "unrelated omega beta\n")
    write_file(repo, "filler_c.py", "unrelated gamma delta\n")
    settings = make_settings(tmp_path, code_top_k=5, runbook_top_k=0, chunk_size_lines=10)
    embedder = RuleEmbedder(
        document_rules=[
            ("sharedtoken PRIMARY_DENSE", [1.0, 0.0]),
            ("PRIMARY_DENSE", [0.8, 0.6]),
        ],
        query_vector=[1.0, 0.0],
    )
    indexer = RepoIndexer(settings, embedder)
    repo_id = indexer.index_repository(repo, include_runbooks=False).repo_id
    retriever = HybridRetriever(settings, embedder)

    outcome = retriever.search_with_warnings(
        "sharedtoken semantic probe", repo_id, top_k=5, runbook_top_k=0
    )
    results = outcome.chunks

    assert outcome.warnings == []
    assert results[0].metadata.path == "both.py"
    assert results[0].dense_rank == 1
    assert results[0].bm25_rank == 1
    assert results[0].rrf_score == pytest.approx(2.0 / (60 + 1))

    dense_only = next(chunk for chunk in results if chunk.metadata.path == "dense.py")
    lexical_only = next(chunk for chunk in results if chunk.metadata.path == "lexical.py")
    assert dense_only.dense_rank == 2
    assert dense_only.bm25_rank is None
    assert dense_only.rrf_score == pytest.approx(1.0 / (60 + 2))
    assert lexical_only.bm25_rank == 2
    assert lexical_only.dense_rank is None or lexical_only.dense_rank >= 3
    assert lexical_only.rrf_score >= 1.0 / (60 + 2) - 1e-9


def test_dense_retrieval_works_without_lexical_overlap(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "dense.py", "PRIMARY_DENSE only\n")
    write_file(repo, "other.py", "completely unrelated words\n")
    settings = make_settings(tmp_path, code_top_k=2)
    embedder = RuleEmbedder(
        document_rules=[("PRIMARY_DENSE", [1.0, 0.0])],
        query_vector=[1.0, 0.0],
        default_document=[0.0, 1.0],
    )
    repo_id = RepoIndexer(settings, embedder).index_repository(
        repo, include_runbooks=False
    ).repo_id
    retriever = HybridRetriever(settings, embedder)

    results = retriever.search("semantic probe", repo_id, top_k=2, runbook_top_k=0)

    assert results
    assert results[0].metadata.path == "dense.py"
    assert results[0].dense_rank == 1
    assert results[0].bm25_rank is None


def test_dense_failure_degrades_to_lexical_results(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "both.py", "sharedtoken PRIMARY_DENSE\n")
    write_file(repo, "lexical.py", "sharedtoken lexical filler words\n")
    settings = make_settings(tmp_path, code_top_k=3)
    failing_embedder = RuleEmbedder(
        document_rules=[("sharedtoken PRIMARY_DENSE", [1.0, 0.0])],
        query_vector=[1.0, 0.0],
        fail_query=True,
    )
    repo_id = RepoIndexer(settings, failing_embedder).index_repository(
        repo, include_runbooks=False
    ).repo_id
    retriever = HybridRetriever(settings, failing_embedder)

    outcome = retriever.search_with_warnings("sharedtoken", repo_id, top_k=3, runbook_top_k=0)

    assert outcome.chunks
    assert all(chunk.dense_rank is None for chunk in outcome.chunks)
    assert all(chunk.bm25_rank is not None for chunk in outcome.chunks)
    assert any("dense retrieval failed" in warning for warning in outcome.warnings)
    assert outcome.chunks[0].metadata.path == "both.py"


def test_lexical_failure_degrades_to_dense_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "dense.py", "PRIMARY_DENSE only\n")
    write_file(repo, "other.py", "unrelated content\n")
    settings = make_settings(tmp_path, code_top_k=2)
    embedder = RuleEmbedder(
        document_rules=[("PRIMARY_DENSE", [1.0, 0.0])],
        query_vector=[1.0, 0.0],
        default_document=[0.0, 1.0],
    )
    repo_id = RepoIndexer(settings, embedder).index_repository(
        repo, include_runbooks=False
    ).repo_id
    retriever = HybridRetriever(settings, embedder)

    def _broken_bm25(*args: object, **kwargs: object) -> object:
        raise RuntimeError("bm25 exploded")

    monkeypatch.setattr(retriever_module, "BM25Okapi", _broken_bm25)

    outcome = retriever.search_with_warnings(
        "PRIMARY_DENSE semantic probe", repo_id, top_k=2, runbook_top_k=0
    )

    assert outcome.chunks
    assert outcome.chunks[0].metadata.path == "dense.py"
    assert outcome.chunks[0].dense_rank == 1
    assert all(chunk.bm25_rank is None for chunk in outcome.chunks)
    assert any("lexical retrieval failed" in warning for warning in outcome.warnings)


def test_runbooks_are_indexed_and_retrieved_separately(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write_file(repo, "train.py", "def train():\n    return 'baseline'\n")
    runbooks = tmp_path / "runbooks"
    write_file(
        runbooks,
        "cuda-oom.md",
        "# CUDA Out of Memory\n"
        "Reduce batch size and enable gradient accumulation.\n"
        "Use mixed precision and torch.cuda.empty_cache between phases.\n",
    )
    write_file(
        runbooks,
        "config-env.md",
        "# Config Environment\n"
        "Pass missing environment variables through Docker Compose and GitHub Actions.\n",
    )
    settings = make_settings(tmp_path, runbook_top_k=1)
    embedder = HashEmbedder()
    indexer = RepoIndexer(settings, embedder)

    response = indexer.index_repository(repo, include_runbooks=True)

    assert response.runbook_chunks >= 2
    runbook_collection = get_collection(
        get_chroma_client(settings.resolved_chroma_dir()),
        settings.chroma_runbook_collection,
    )
    stored = runbook_collection.get(where={"repo_id": RUNBOOK_REPO_ID}, include=["metadatas"])
    assert stored["ids"]
    assert all(meta["source_type"] == "runbook" for meta in stored["metadatas"])
    assert all(meta["repo_id"] == "global" for meta in stored["metadatas"])
    assert all(meta["path"].startswith("runbooks/") for meta in stored["metadatas"])

    retriever = HybridRetriever(settings, embedder)
    results = retriever.search(
        "CUDA out of memory reduce batch size gradient accumulation",
        response.repo_id,
        top_k=3,
        runbook_top_k=1,
    )
    runbook_results = [chunk for chunk in results if chunk.metadata.source_type == SourceType.RUNBOOK]

    assert len(runbook_results) == 1
    assert runbook_results[0].metadata.path == "runbooks/cuda-oom.md"
    assert runbook_results[0].metadata.start_line == 1
    assert "Reduce batch size" in runbook_results[0].content

    reindex = indexer.index_repository(repo, include_runbooks=True)
    assert reindex.removed_chunks == 0
    assert reindex.runbook_chunks == response.runbook_chunks


def test_retrieval_honors_top_k_and_ignores_other_repositories(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, code_top_k=2)
    embedder = HashEmbedder()
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    write_file(repo_a, "a.py", "alpha_token = 1\n")
    write_file(repo_b, "b.py", "alpha_token = 2\n")
    indexer = RepoIndexer(settings, embedder)
    id_a = indexer.index_repository(repo_a, include_runbooks=False).repo_id
    indexer.index_repository(repo_b, include_runbooks=False)

    retriever = HybridRetriever(settings, embedder)
    results = retriever.search("alpha_token", id_a, top_k=2, runbook_top_k=1)

    assert len(results) == 1
    assert results[0].metadata.repo_id == id_a
    assert results[0].metadata.path == "a.py"


def test_empty_query_and_zero_limits(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    retriever = HybridRetriever(settings, HashEmbedder())

    outcome = retriever.search_with_warnings("   ", "repo-missing")
    assert outcome.chunks == []
    assert outcome.warnings == ["Retrieval skipped because the query was empty."]
    assert retriever.search("anything", "repo-missing", top_k=0, runbook_top_k=0) == []


def test_parse_log_hints_align_with_failure_categories() -> None:
    assert FailureCategory.CUDA_OOM.value == "cuda_oom"
    assert FailureCategory.TENSOR_SHAPE_MISMATCH.value == "tensor_shape_mismatch"
    assert FailureCategory.LINUX_PERMISSION_PATH.value == "linux_permission_path"


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("TRACEPILOT_RUN_INTEGRATION") != "1",
    reason="Set TRACEPILOT_RUN_INTEGRATION=1 to run the real SentenceTransformer test",
)
def test_real_sentence_transformer_embedder_returns_normalized_vectors() -> None:
    embedder = SentenceTransformerEmbedder("all-MiniLM-L6-v2", device="cpu")
    vectors = embedder.embed_documents(["cuda out of memory", "tensor shape mismatch"])
    query = embedder.embed_query("GPU memory error")

    assert len(vectors) == 2
    assert len(query) == len(vectors[0])
    assert math.isclose(sum(value * value for value in query), 1.0, rel_tol=1e-3)
