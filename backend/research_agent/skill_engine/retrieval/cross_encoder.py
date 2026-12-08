from threading import Lock


class CrossEncoderRanker:
    def __init__(self, model_id: str):
        self.model_id = model_id
        self._model = None
        self._lock = Lock()

    def rank(self, query: str, records: list[dict], limit: int, minimum: float) -> list[dict]:
        if not records:
            return []
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder
                self._model = CrossEncoder(self.model_id, local_files_only=True, device='cpu')
            scores = self._model.predict([(query, row['search_text']) for row in records], show_progress_bar=False)
        ranked = [dict(row, cross_score=float(score)) for row, score in zip(records, scores, strict=True)
                  if float(score) >= minimum]
        return sorted(ranked, key=lambda row: (-row['cross_score'], row['skill_id']))[:limit]
