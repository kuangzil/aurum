from threading import Lock


class Reranker:
    def __init__(self, model: str):
        self.model_id = model
        self._model = None
        self._lock = Lock()

    def rank(self, query: str, messages: list[dict]) -> list[dict]:
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder
                self._model = CrossEncoder(self.model_id, local_files_only=True, device='cpu')
            scores = self._model.predict([(query, message['content']) for message in messages],
                                         show_progress_bar=False)
        ranked = [dict(message, cross_encoder_score=float(score))
                  for message, score in zip(messages, scores, strict=True)]
        return sorted(ranked, key=lambda message: message['cross_encoder_score'], reverse=True)[:5]
