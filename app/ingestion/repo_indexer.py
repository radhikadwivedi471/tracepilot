"""AST-aware repository chunking and persistent ChromaDB indexing."""

from __future__ import annotations

import ast
import hashlib
import logging
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.errors import RepositoryIndexError
from app.rag.embeddings import Embedder, SentenceTransformerEmbedder
from app.schemas import ChunkMetadata, IndexResponse, SourceType

logger = logging.getLogger(__name__)

RUNBOOK_REPO_ID = "global"
_EMBED_BATCH_SIZE = 128
_DELETE_BATCH_SIZE = 256

_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        "dist",
        "build",
        "site-packages",
        ".idea",
        ".vscode",
        ".tracepilot",
        "data",
        "models",
        "checkpoints",
        "wandb",
        "mlruns",
        ".ipynb_checkpoints",
        "target",
        "htmlcov",
    }
)
_EXCLUDED_FILENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "Pipfile.lock",
        "uv.lock",
        "composer.lock",
    }
)
_SPECIAL_FILENAMES = frozenset({"Dockerfile", "Containerfile", "Makefile", "Procfile"})
_SUFFIX_LANGUAGE = {
    ".py": "python",
    ".pyi": "python",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".json": "json",
    ".jsonl": "json",
    ".cfg": "ini",
    ".ini": "ini",
    ".sh": "bash",
    ".bash": "bash",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
}


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    """A single embedded unit ready for storage."""

    chunk_id: str
    content: str
    metadata: ChunkMetadata


def repository_id(repo_path: str | Path) -> str:
    """Return a stable, path-derived namespace ID for a repository."""
    normalized = os.path.normcase(str(Path(repo_path).resolve()))
    digest = hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()
    return f"repo-{digest[:24]}"


def get_chroma_client(chroma_dir: str | Path) -> Any:
    """Create a persistent ChromaDB client rooted at ``chroma_dir``."""
    directory = Path(chroma_dir)
    directory.mkdir(parents=True, exist_ok=True)
    import chromadb

    return chromadb.PersistentClient(path=str(directory))


def get_collection(client: Any, name: str) -> Any:
    """Get or create a cosine-distance collection."""
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"},
    )


class RepoIndexer:
    """Index source code and operational runbooks into ChromaDB."""

    def __init__(self, settings: Settings, embedder: Embedder | None = None) -> None:
        self.settings = settings
        self._embedder = embedder
        self._embedder_lock = threading.Lock()
        self._index_lock = threading.RLock()

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            with self._embedder_lock:
                if self._embedder is None:
                    self._embedder = SentenceTransformerEmbedder(
                        self.settings.embedding_model,
                        device=self.settings.embedding_device,
                        batch_size=self.settings.embedding_batch_size,
                    )
        return self._embedder

    def index_repository(
        self, repo_path: str | Path, *, include_runbooks: bool = True
    ) -> IndexResponse:
        """Replace the stored chunks for a repository and optionally runbooks."""
        started = time.perf_counter()
        resolved = self.settings.resolve_repo_path(repo_path)
        repo_id = repository_id(resolved)
        code_chunks = self.collect_repository_chunks(resolved, repo_id)

        runbook_chunks: list[DocumentChunk] = []
        runbooks_dir = self.settings.resolved_runbooks_dir()
        index_runbooks = include_runbooks and runbooks_dir.is_dir()

        try:
            with self._index_lock:
                code_collection = get_collection(
                    get_chroma_client(self.settings.resolved_chroma_dir()),
                    self.settings.chroma_code_collection,
                )
                removed = self._replace_namespace(code_collection, repo_id, code_chunks)

                runbook_removed = 0
                if index_runbooks:
                    runbook_chunks = self.collect_runbook_chunks()
                    runbook_collection = get_collection(
                        get_chroma_client(self.settings.resolved_chroma_dir()),
                        self.settings.chroma_runbook_collection,
                    )
                    runbook_removed = self._replace_namespace(
                        runbook_collection, RUNBOOK_REPO_ID, runbook_chunks
                    )
        except RepositoryIndexError:
            raise
        except Exception as exc:
            raise RepositoryIndexError(f"Repository indexing failed: {exc}") from exc

        return IndexResponse(
            repo_id=repo_id,
            files_indexed=len({chunk.metadata.path for chunk in code_chunks}),
            code_chunks=len(code_chunks),
            runbook_chunks=len(runbook_chunks),
            removed_chunks=removed + runbook_removed,
            duration_seconds=time.perf_counter() - started,
        )

    def collect_repository_chunks(self, repo_path: str | Path, repo_id: str) -> list[DocumentChunk]:
        """Collect code and config chunks from a repository without writing to Chroma."""
        resolved = self.settings.resolve_repo_path(repo_path)
        chunks: list[DocumentChunk] = []
        for path in self._iter_source_files(resolved):
            relative = path.relative_to(resolved).as_posix()
            source = self._read_text(path)
            if source is None:
                continue
            chunks.extend(self._chunk_file(path, relative, source, SourceType.CODE, repo_id))
        return chunks

    def collect_runbook_chunks(self) -> list[DocumentChunk]:
        """Collect chunks from the configured runbook directory."""
        runbooks_dir = self.settings.resolved_runbooks_dir()
        if not runbooks_dir.is_dir():
            return []
        chunks: list[DocumentChunk] = []
        for path in self._iter_source_files(runbooks_dir):
            relative = f"runbooks/{path.relative_to(runbooks_dir).as_posix()}"
            source = self._read_text(path)
            if source is None:
                continue
            language = "markdown" if path.suffix.lower() in {".md", ".markdown"} else "text"
            lines = source.splitlines()
            for start, end in self._window_ranges(1, len(lines)):
                chunk = self._make_chunk(
                    path=relative,
                    lines=lines,
                    start=start,
                    end=end,
                    symbol="",
                    kind="window",
                    language=language,
                    source_type=SourceType.RUNBOOK,
                    repo_id=RUNBOOK_REPO_ID,
                )
                if chunk is not None:
                    chunks.append(chunk)
        return chunks

    def _iter_source_files(self, root: Path) -> Iterator[Path]:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in _EXCLUDED_DIRS and not (current / name).is_symlink()
            )
            for filename in sorted(filenames):
                candidate = current / filename
                if self._is_indexable_file(candidate):
                    yield candidate

    def _is_indexable_file(self, path: Path) -> bool:
        name = path.name
        lower_name = name.lower()
        if path.is_symlink() or not path.is_file():
            return False
        if lower_name.startswith(".env") or name in _EXCLUDED_FILENAMES:
            return False
        suffix = path.suffix.lower()
        is_special = (
            name in _SPECIAL_FILENAMES
            or name.startswith("Dockerfile.")
            or lower_name.endswith(".dockerfile")
        )
        if not is_special and suffix not in _SUFFIX_LANGUAGE:
            return False
        try:
            size = path.stat().st_size
        except OSError:
            return False
        return 0 < size <= self.settings.max_index_file_bytes

    def _read_text(self, path: Path) -> str | None:
        try:
            raw = path.read_bytes()
        except OSError:
            logger.warning("Skipping unreadable file during indexing: %s", path.name)
            return None
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8-sig", errors="replace")

    def _chunk_file(
        self,
        path: Path,
        relative: str,
        source: str,
        source_type: SourceType,
        repo_id: str,
    ) -> list[DocumentChunk]:
        name = path.name
        suffix = path.suffix.lower()
        if name.startswith("Dockerfile") or name.endswith(".dockerfile") or name == "Containerfile":
            language = "dockerfile"
        elif name == "Makefile":
            language = "makefile"
        elif name == "Procfile":
            language = "text"
        else:
            language = _SUFFIX_LANGUAGE.get(suffix, "text")

        lines = source.splitlines()
        if suffix == ".py" and source_type == SourceType.CODE:
            chunks = self._chunk_python(relative, source, lines, repo_id)
            if chunks:
                return chunks

        chunks = []
        for start, end in self._window_ranges(1, len(lines)):
            chunk = self._make_chunk(
                path=relative,
                lines=lines,
                start=start,
                end=end,
                symbol="",
                kind="window",
                language=language,
                source_type=source_type,
                repo_id=repo_id,
            )
            if chunk is not None:
                chunks.append(chunk)
        return chunks

    def _chunk_python(
        self,
        relative: str,
        source: str,
        lines: list[str],
        repo_id: str,
    ) -> list[DocumentChunk]:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            return []
        if not tree.body:
            return []

        chunks: list[DocumentChunk] = []

        def add_chunk(
            start: int,
            end: int,
            symbol: str,
            kind: str,
        ) -> None:
            chunk = self._make_chunk(
                path=relative,
                lines=lines,
                start=start,
                end=end,
                symbol=symbol,
                kind=kind,
                language="python",
                source_type=SourceType.CODE,
                repo_id=repo_id,
            )
            if chunk is not None:
                chunks.append(chunk)

        def bounded(start: int, end: int) -> tuple[int, int] | None:
            start = max(1, start)
            end = min(len(lines), end)
            return (start, end) if start <= end else None

        def fits_budget(start: int, end: int) -> bool:
            if end - start + 1 > self.settings.chunk_size_lines:
                return False
            content = "\n".join(lines[start - 1 : end])
            return len(content) <= self.settings.max_index_file_bytes

        def emit_range(start: int, end: int, symbol: str, kind: str) -> None:
            bounds = bounded(start, end)
            if bounds is None:
                return
            window_start, window_end = bounds
            if fits_budget(window_start, window_end):
                add_chunk(window_start, window_end, symbol, kind)
                return
            for part_start, part_end in self._window_ranges(window_start, window_end):
                add_chunk(part_start, part_end, symbol, kind)

        def emit_class(node: ast.ClassDef, qualname: str) -> None:
            class_start = self._node_start(node)
            class_end = self._node_end(node)
            if fits_budget(class_start, class_end):
                add_chunk(class_start, class_end, qualname, "class")
                return

            boundary = class_start
            for child in node.body:
                if not isinstance(
                    child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    continue
                member_start = self._node_start(child)
                emit_range(boundary, member_start - 1, qualname, "class")
                member_qualname = f"{qualname}.{child.name}"
                if isinstance(child, ast.ClassDef):
                    emit_class(child, member_qualname)
                else:
                    emit_range(
                        member_start,
                        self._node_end(child),
                        member_qualname,
                        "method",
                    )
                boundary = max(boundary, self._node_end(child) + 1)
            emit_range(boundary, class_end, qualname, "class")

        module_start: int | None = None
        module_end: int | None = None

        def flush_module() -> None:
            nonlocal module_start, module_end
            if module_start is not None and module_end is not None:
                emit_range(module_start, module_end, "", "module")
            module_start = None
            module_end = None

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                flush_module()
                emit_range(
                    self._node_start(node),
                    self._node_end(node),
                    node.name,
                    "function",
                )
            elif isinstance(node, ast.ClassDef):
                flush_module()
                emit_class(node, node.name)
            else:
                node_start = self._node_start(node)
                node_end = self._node_end(node)
                if module_start is None:
                    module_start = node_start
                module_end = node_end
        flush_module()

        return chunks

    @staticmethod
    def _node_start(node: ast.AST) -> int:
        start = int(getattr(node, "lineno", 1))
        decorators = getattr(node, "decorator_list", [])
        if decorators:
            start = min(start, *(int(getattr(item, "lineno", start)) for item in decorators))
        return max(1, start)

    @staticmethod
    def _node_end(node: ast.AST) -> int:
        end = getattr(node, "end_lineno", None)
        if end is None:
            end = getattr(node, "lineno", 1)
        return max(1, int(end))

    def _window_ranges(self, start_line: int, end_line: int) -> Iterator[tuple[int, int]]:
        if end_line < start_line:
            return
        size = self.settings.chunk_size_lines
        step = max(1, size - self.settings.chunk_overlap_lines)
        start = start_line
        while start <= end_line:
            end = min(start + size - 1, end_line)
            yield start, end
            if end >= end_line:
                break
            start += step

    def _make_chunk(
        self,
        *,
        path: str,
        lines: list[str],
        start: int,
        end: int,
        symbol: str,
        kind: str,
        language: str,
        source_type: SourceType,
        repo_id: str,
    ) -> DocumentChunk | None:
        start = max(1, start)
        end = min(len(lines), end)
        while start <= end and not lines[start - 1].strip():
            start += 1
        while end >= start and not lines[end - 1].strip():
            end -= 1
        if start > end:
            return None

        content = "\n".join(lines[start - 1 : end])
        if not content.strip():
            return None

        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        metadata = ChunkMetadata(
            source_type=source_type,
            repo_id=repo_id,
            path=path,
            start_line=start,
            end_line=end,
            symbol=symbol[:300],
            kind=kind[:50],
            language=language[:50],
            content_hash=content_hash,
        )
        identity = (
            f"{source_type.value}|{repo_id}|{path}|{start}|{end}|{kind}|"
            f"{symbol}|{content_hash}"
        )
        chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return DocumentChunk(chunk_id=chunk_id, content=content, metadata=metadata)

    def _replace_namespace(
        self,
        collection: Any,
        repo_id: str,
        chunks: list[DocumentChunk],
    ) -> int:
        existing = collection.get(where={"repo_id": repo_id}, include=["metadatas"])
        existing_ids = list(existing.get("ids") or [])
        new_ids = {chunk.chunk_id for chunk in chunks}
        stale_ids = [chunk_id for chunk_id in existing_ids if chunk_id not in new_ids]

        for start in range(0, len(stale_ids), _DELETE_BATCH_SIZE):
            collection.delete(ids=stale_ids[start : start + _DELETE_BATCH_SIZE])

        for start in range(0, len(chunks), _EMBED_BATCH_SIZE):
            batch = chunks[start : start + _EMBED_BATCH_SIZE]
            texts = [chunk.content for chunk in batch]
            try:
                raw_vectors = self.embedder.embed_documents(texts)
            except Exception as exc:
                raise RepositoryIndexError(f"Embedding failed during indexing: {exc}") from exc
            if len(raw_vectors) != len(batch):
                raise RepositoryIndexError(
                    "Embedding backend returned a mismatched number of vectors"
                )
            vectors = [[float(value) for value in vector] for vector in raw_vectors]
            collection.upsert(
                ids=[chunk.chunk_id for chunk in batch],
                documents=texts,
                embeddings=vectors,
                metadatas=[chunk.metadata.model_dump(mode="json") for chunk in batch],
            )
        return len(stale_ids)
