"""Local sentence-transformer embeddings."""
from threading import Lock
from typing import Protocol


class Embeddings(Protocol):
    model_id: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalEmbeddings:
    def __init__(self, model: str):
        self.model_id = model
        self._model = None
        self._lock = Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer
                # Provision once using the documented setup command, never download on a chat request.
                self._model = SentenceTransformer(self.model_id, local_files_only=True, device='cpu')
            return self._model.encode(texts, normalize_embeddings=True).tolist()
