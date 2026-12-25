"""Hybrid dense + BM25 retrieval fused with Reciprocal Rank Fusion."""

from __future__ import annotations

import logging
import math
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from rank_bm25 import BM25Okapi

from app.config import Settings
from app.ingestion.repo_indexer import (
    RUNBOOK_REPO_ID,
    get_chroma_client,
    get_collection,
)
from app.rag.embeddings import Embedder, SentenceTransformerEmbedder
from app.schemas import ChunkMetadata, RetrievedChunk

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def tokenize(text: str) -> list[str]:
    """Tokenize code and prose, splitting snake_case and camelCase identifiers."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        lowered = raw.lower()
        seen = {lowered}
        tokens.append(lowered)
        for part in re.split(r"_+", raw):
            if not part:
                continue
            part_lower = part.lower()
            if part_lower not in seen:
                seen.add(part_lower)
                tokens.append(part_lower)
            for camel_part in _CAMEL_RE.findall(part):
                camel_lower = camel_part.lower()
                if camel_lower not in seen:
                    seen.add(camel_lower)
                    tokens.append(camel_lower)
    return tokens


@dataclass(frozen=True, slots=True)
class RetrievalOutcome:
    """Retrieved chunks plus non-fatal degradation warnings."""

    chunks: list[RetrievedChunk]
    warnings: list[str]


@dataclass(frozen=True, slots=True)
class _Record:
    chunk_id: str
    content: str
    metadata: ChunkMetadata


class HybridRetriever:
    """Retrieve code chunks and runbooks with RRF-fused dense and lexical search."""

    def __init__(self, settings: Settings, embedder: Embedder | None = None) -> None:
        self.settings = settings
        self._embedder = embedder
        self._embedder_lock = threading.Lock()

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

    def search(
        self,
        query: str,
        repo_id: str,
        *,
        top_k: int | None = None,
        runbook_top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Return relevant code chunks followed by relevant runbook chunks."""
        return self.search_with_warnings(
            query,
            repo_id,
            top_k=top_k,
            runbook_top_k=runbook_top_k,
        ).chunks

    def search_with_warnings(
        self,
        query: str,
        repo_id: str,
        *,
        top_k: int | None = None,
        runbook_top_k: int | None = None,
    ) -> RetrievalOutcome:
        """Return fused chunks and any non-fatal retrieval degradation warnings."""
        warnings: list[str] = []
        if not query or not query.strip():
            warnings.append("Retrieval skipped because the query was empty.")
            return RetrievalOutcome(chunks=[], warnings=warnings)

        code_limit = self.settings.code_top_k if top_k is None else max(0, top_k)
        runbook_limit = (
            self.settings.runbook_top_k if runbook_top_k is None else max(0, runbook_top_k)
        )

        chunks: list[RetrievedChunk] = []
        if code_limit:
            chunks.extend(
                self._search_collection(
                    collection_name=self.settings.chroma_code_collection,
                    repo_id=repo_id,
                    query=query,
                    top_k=code_limit,
                    label="Code",
                    warnings=warnings,
                )
            )
        if runbook_limit:
            chunks.extend(
                self._search_collection(
                    collection_name=self.settings.chroma_runbook_collection,
                    repo_id=RUNBOOK_REPO_ID,
                    query=query,
                    top_k=runbook_limit,
                    label="Runbook",
                    warnings=warnings,
                )
            )
        return RetrievalOutcome(chunks=chunks, warnings=warnings)

    def _search_collection(
        self,
        *,
        collection_name: str,
        repo_id: str,
        query: str,
        top_k: int,
        label: str,
        warnings: list[str],
    ) -> list[RetrievedChunk]:
        try:
            client = get_chroma_client(self.settings.resolved_chroma_dir())
            collection = get_collection(client, collection_name)
            records = self._load_records(collection, repo_id)
        except Exception as exc:
            logger.warning("%s retrieval store unavailable: %s", label, exc)
            warnings.append(
                f"{label} retrieval unavailable: {type(exc).__name__}: {str(exc)[:200]}"
            )
            return []

        if not records:
            return []

        record_by_id = {record.chunk_id: record for record in records}
        pool_size = max(top_k, min(self.settings.candidate_pool_size, len(records)))

        dense_ids: list[str] = []
        try:
            query_vector = self.embedder.embed_query(query)
            result = collection.query(
                query_embeddings=[query_vector],
                n_results=min(pool_size, len(records)),
                where={"repo_id": repo_id},
                include=["distances"],
            )
            raw_ids = (result.get("ids") or [[]])[0] or []
            dense_ids = [chunk_id for chunk_id in raw_ids if chunk_id in record_by_id]
        except Exception as exc:
            logger.warning("%s dense retrieval failed: %s", label, exc)
            warnings.append(
                f"{label} dense retrieval failed; using lexical results: "
                f"{type(exc).__name__}: {str(exc)[:200]}"
            )

        lexical_ids: list[str] = []
        try:
            lexical_ids = self._bm25_ranking(records, query, pool_size)
        except Exception as exc:
            logger.warning("%s lexical retrieval failed: %s", label, exc)
            warnings.append(
                f"{label} lexical retrieval failed; using dense results: "
                f"{type(exc).__name__}: {str(exc)[:200]}"
            )

        return self._fuse(dense_ids, lexical_ids, record_by_id, top_k)

    def _load_records(self, collection: Any, repo_id: str) -> list[_Record]:
        result = collection.get(
            where={"repo_id": repo_id},
            include=["documents", "metadatas"],
        )
        ids = list(result.get("ids") or [])
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []

        records: list[_Record] = []
        for index, chunk_id in enumerate(ids):
            if index >= len(documents) or index >= len(metadatas):
                continue
            content = documents[index]
            metadata_raw = metadatas[index]
            if not isinstance(content, str) or not isinstance(metadata_raw, dict):
                continue
            try:
                metadata = ChunkMetadata.model_validate(metadata_raw)
            except Exception as exc:
                logger.warning("Skipping chunk with invalid metadata %s: %s", chunk_id, exc)
                continue
            if metadata.repo_id != repo_id:
                continue
            records.append(_Record(chunk_id=str(chunk_id), content=content, metadata=metadata))

        records.sort(
            key=lambda record: (
                record.metadata.path,
                record.metadata.start_line,
                record.chunk_id,
            )
        )
        return records

    def _bm25_ranking(self, records: Sequence[_Record], query: str, limit: int) -> list[str]:
        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        document_tokens = [tokenize(record.content) for record in records]
        if not any(document_tokens):
            return []
        query_set = set(query_tokens)

        overlaps: dict[int, int] = {}
        for index, tokens in enumerate(document_tokens):
            overlap = len(query_set.intersection(tokens))
            if overlap:
                overlaps[index] = overlap
        if not overlaps:
            return []

        if len(records) == 1:
            raw_scores = [1.0]
        else:
            scores = BM25Okapi(document_tokens).get_scores(query_tokens)
            raw_scores = [float(score) for score in scores]

        ranked: list[tuple[int, float, int]] = []
        for index, overlap in overlaps.items():
            score = raw_scores[index] if index < len(raw_scores) else 0.0
            if not math.isfinite(score):
                score = 0.0
            ranked.append((index, score, overlap))

        ranked.sort(
            key=lambda item: (
                -item[1],
                -item[2],
                records[item[0]].metadata.path,
                records[item[0]].metadata.start_line,
                records[item[0]].chunk_id,
            )
        )
        return [records[index].chunk_id for index, _, _ in ranked[:limit]]

    def _fuse(
        self,
        dense_ids: Sequence[str],
        lexical_ids: Sequence[str],
        record_by_id: dict[str, _Record],
        top_k: int,
    ) -> list[RetrievedChunk]:
        dense_ranks = {chunk_id: rank for rank, chunk_id in enumerate(dense_ids, start=1)}
        lexical_ranks = {
            chunk_id: rank for rank, chunk_id in enumerate(lexical_ids, start=1)
        }
        k = self.settings.rrf_k

        scored: list[tuple[float, int | None, int | None, _Record]] = []
        for chunk_id in set(dense_ranks) | set(lexical_ranks):
            record = record_by_id.get(chunk_id)
            if record is None:
                continue
            dense_rank = dense_ranks.get(chunk_id)
            lexical_rank = lexical_ranks.get(chunk_id)
            score = 0.0
            if dense_rank is not None:
                score += 1.0 / (k + dense_rank)
            if lexical_rank is not None:
                score += 1.0 / (k + lexical_rank)
            scored.append((score, dense_rank, lexical_rank, record))

        scored.sort(
            key=lambda item: (
                -item[0],
                item[1] if item[1] is not None else 10**9,
                item[2] if item[2] is not None else 10**9,
                item[3].metadata.path,
                item[3].metadata.start_line,
                item[3].chunk_id,
            )
        )

        return [
            RetrievedChunk(
                chunk_id=record.chunk_id,
                content=record.content,
                metadata=record.metadata,
                rrf_score=score,
                dense_rank=dense_rank,
                bm25_rank=lexical_rank,
            )
            for score, dense_rank, lexical_rank, record in scored[:top_k]
        ]
