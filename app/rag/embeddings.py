"""Embedding backends for dense retrieval."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from app.errors import RetrievalError


@runtime_checkable
class Embedder(Protocol):
    """Minimal interface required by the indexer and retriever."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of documents."""

    def embed_query(self, text: str) -> list[float]:
        """Embed a single retrieval query."""


class SentenceTransformerEmbedder:
    """Lazy, thread-safe wrapper around SentenceTransformers."""

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        *,
        device: str = "cpu",
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self._model: Any | None = None
        self._load_lock = threading.Lock()

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except Exception as exc:  # pragma: no cover - dependency/runtime failure
                raise RetrievalError(
                    "sentence-transformers is not available; install the RAG dependencies"
                ) from exc
            try:
                model = SentenceTransformer(self.model_name, device=self.device)
            except Exception as exc:
                raise RetrievalError(
                    f"Unable to load embedding model '{self.model_name}': {exc}"
                ) from exc
            self._model = model
            return model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        try:
            encoded = model.encode(
                list(texts),
                batch_size=self.batch_size,
                show_progress_bar=False,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        except Exception as exc:
            raise RetrievalError(f"Embedding generation failed: {exc}") from exc

        if hasattr(encoded, "tolist"):
            encoded = encoded.tolist()
        vectors: list[list[float]] = []
        for vector in encoded:
            vectors.append([float(value) for value in vector])
        if len(vectors) != len(texts):
            raise RetrievalError(
                "Embedding backend returned an unexpected number of vectors"
            )
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_documents([text])
        return vectors[0]
