"""Text vectors: a multilingual Sentence Transformers model, or word hashing without it."""

import hashlib
import re
import unicodedata
from typing import Protocol

import numpy as np

from .db import Database

SEMANTIC_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class Backend(Protocol):
    """The thresholds are cosine similarities. Each backend has its own scale."""

    name: str
    suitable: float  # A folder is worth suggesting ahead of leaving the file where it is.
    confident: float  # A folder is a clear match.
    neighbour_threshold: float  # A past decision was about a similar file.

    def encode(self, texts: list[str]) -> np.ndarray: ...


class LexicalBackend:
    """Hashed words and character trigrams. Needs no download; matches spelling, not meaning."""

    name = "lexical-1"
    suitable = 0.2
    confident = 0.3
    neighbour_threshold = 0.3
    size = 1024

    def encode(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.size), dtype=np.float32)
        for row, text in enumerate(texts):
            for feature, weight in self._features(text):
                digest = hashlib.blake2b(feature.encode(), digest_size=4).digest()
                matrix[row, int.from_bytes(digest) % self.size] += weight
        return _normalise(np.sqrt(matrix))

    @staticmethod
    def _features(text: str):
        folded = unicodedata.normalize("NFKD", text.lower())
        folded = "".join(c for c in folded if not unicodedata.combining(c))
        for word in re.findall(r"[^\W_]{2,}", folded):
            yield word, 1.0
            if len(word) >= 5:  # Links "invoice" with "invoices", and "recipe" with "recipes".
                yield f"^{word[:5]}", 1.0
            padded = f"#{word}#"
            for i in range(len(padded) - 2):
                yield padded[i : i + 3], 0.15


class SemanticBackend:
    name = "minilm-multilingual-1"
    suitable = 0.35
    confident = 0.5
    neighbour_threshold = 0.5

    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer

        try:
            self._model = SentenceTransformer(SEMANTIC_MODEL, device="cpu", local_files_only=True)
        except OSError:  # Not downloaded yet.
            self._model = SentenceTransformer(SEMANTIC_MODEL, device="cpu")

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self._model.encode(texts, batch_size=64, show_progress_bar=False)
        return _normalise(np.asarray(vectors, dtype=np.float32))


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def encode_cached(backend: Backend, texts: list[str], database: Database) -> np.ndarray:
    """Encode texts, reusing vectors already stored for the same backend and text."""
    if not texts:
        return np.zeros((0, 1), dtype=np.float32)
    digests = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
    known: dict[str, np.ndarray] = {}
    for start in range(0, len(digests), 500):
        chunk = digests[start : start + 500]
        marks = ",".join("?" * len(chunk))
        for row in database.rows(
            f"SELECT digest, vector FROM vectors WHERE backend = ? AND digest IN ({marks})",
            (backend.name, *chunk),
        ):
            known[row["digest"]] = np.frombuffer(row["vector"], dtype=np.float32)

    missing = {d: t for d, t in zip(digests, texts, strict=True) if d not in known}
    if missing:
        vectors = backend.encode(list(missing.values()))
        known.update(zip(missing, vectors, strict=True))
        with database.transaction() as connection:
            connection.executemany(
                "INSERT OR REPLACE INTO vectors (backend, digest, vector) VALUES (?, ?, ?)",
                [(backend.name, d, known[d].tobytes()) for d in missing],
            )
    return np.stack([known[digest] for digest in digests])
