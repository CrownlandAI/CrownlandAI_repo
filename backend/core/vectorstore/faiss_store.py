# backend/core/vectorstore/faiss_store.py
from __future__ import annotations
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

try:  # optional dependency; only required when FAISS retrieval is active
    import faiss  # type: ignore
except ImportError:  # pragma: no cover - allow running without FAISS
    faiss = None  # type: ignore[assignment]

if TYPE_CHECKING:  # pragma: no cover - typing helper
    import faiss as _faiss_mod  # type: ignore


def _require_faiss() -> Any:
    if faiss is None:
        raise RuntimeError(
            "FAISS library is not installed. Install `faiss-cpu` (or GPU variant) "
            "to enable vector search or disable retrieval features."
        )
    return faiss

class FaissStore:
    """
    Persistenter FAISS-Store mit JSON-Metadatei.
    - Index:  <path>/faiss.index
    - Meta:   <path>/meta.json  (UTF-8, echtes JSON)
    Schema meta.json:
    {
      "version": 1,
      "dim": <int>,
      "count": <int>,
      "texts": [<str>, ...],
      "metadata": [<dict>, ...]
    }
    """

    META_FILENAME = "meta.json"
    INDEX_FILENAME = "faiss.index"
    META_VERSION = 1

    def __init__(self, path: Path):
        self.path = Path(path)
        self.index_file = self.path / self.INDEX_FILENAME
        self.meta_file = self.path / self.META_FILENAME

        self._texts: List[str] = []
        self._metadata: List[Dict[str, Any]] = []
        self._vectors: List[np.ndarray] = []
        if TYPE_CHECKING:  # pragma: no cover
            self.index: Optional["_faiss_mod.Index"] = None
        else:
            self.index = None
        self._dim: Optional[int] = None

    # ---------- Build ----------

    def add(self, items: Sequence[Dict[str, Any]]) -> None:
        """
        items: [{ "text": str, "metadata": dict, "embedding": Sequence[float] }, ...]
        """
        if not items:
            return
        for it in items:
            emb = np.asarray(it["embedding"], dtype="float32")
            if self._dim is None:
                self._dim = int(emb.shape[-1])
            elif emb.shape[-1] != self._dim:
                raise ValueError(f"Embedding dimensionality mismatch: got {emb.shape[-1]}, expected {self._dim}")
            self._vectors.append(emb)
            self._texts.append(it["text"])
            self._metadata.append(dict(it.get("metadata") or {}))

    def save(self) -> None:
        """
        Schreibt FAISS-Index + JSON-Metadatei. Kein Pickle.
        """
        if not self._vectors:
            # Nichts zu persistieren
            return

        os.makedirs(self.path, exist_ok=True)

        vecs = np.vstack(self._vectors).astype("float32", copy=False)
        dim = int(vecs.shape[1])
        faiss_mod = _require_faiss()
        index = faiss_mod.IndexFlatL2(dim)
        index.add(vecs)
        faiss_mod.write_index(index, str(self.index_file))

        meta = {
            "version": self.META_VERSION,
            "dim": dim,
            "count": int(vecs.shape[0]),
            "texts": self._texts,
            "metadata": self._metadata,
        }
        with open(self.meta_file, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)

        # In-Memory-Zustand aktualisieren
        self.index = index

    # ---------- Load ----------

    def load(self) -> bool:
        """
        Lädt Index + JSON. Liefert False, wenn Dateien fehlen.
        Wirft eine klar verständliche Exception bei Inkonsistenzen oder Legacy-Dateien.
        """
        if not self.index_file.exists() or not self.meta_file.exists():
            return False

        # JSON lesen – schlägt das fehl, ist es sehr wahrscheinlich eine alte Pickle-Datei
        try:
            with open(self.meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception as ex:
            # Expliziter Hinweis statt "Unknown Error"
            raise RuntimeError(
                "Metadatei ist kein gültiges JSON. Vermutlich Legacy-Pickle unter meta.json. "
                "Bitte einmalig Migration ausführen: scripts/migrate_faiss_meta_pickle_to_json.py"
            ) from ex

        faiss_mod = _require_faiss()
        self.index = faiss_mod.read_index(str(self.index_file))

        # Plausibilitätschecks
        dim_json = int(meta.get("dim"))
        count_json = int(meta.get("count"))
        texts = meta.get("texts")
        metadata = meta.get("metadata")

        if self.index.d != dim_json:
            raise ValueError(f"Dimension mismatch: index.d={self.index.d} vs meta.dim={dim_json}")
        if self.index.ntotal != count_json:
            raise ValueError(f"Count mismatch: index.ntotal={self.index.ntotal} vs meta.count={count_json}")
        if not isinstance(texts, list) or not isinstance(metadata, list):
            raise ValueError("meta.json: 'texts'/'metadata' müssen Listen sein")
        if len(texts) != count_json or len(metadata) != count_json:
            raise ValueError("meta.json: Längen von 'texts'/'metadata' passen nicht zu 'count'")

        self._texts = [str(t) for t in texts]
        self._metadata = [dict(m) for m in metadata]
        self._dim = dim_json
        self._vectors = []  # nicht geladen; bei Bedarf aus Index rekonstruierbar
        return True

    # ---------- Introspection ----------

    @property
    def texts(self) -> List[str]:
        return self._texts

    @property
    def metadata(self) -> List[Dict[str, Any]]:
        return self._metadata

    @property
    def dim(self) -> Optional[int]:
        return self._dim

    @property
    def count(self) -> int:
        if self.index is not None:
            return int(self.index.ntotal)
        return len(self._vectors)

    # ---------- Retrieval ----------

    def _get_xb(self) -> np.ndarray:
        """
        Rekonstruiert (nur bei IndexFlat) die Vektormatrix aus dem Index für MMR.
        """
        if self.index is None:
            raise RuntimeError("Index ist nicht geladen")
        try:
            faiss_mod = _require_faiss()
            xb = faiss_mod.vector_to_array(self.index.xb)
            xb = xb.reshape(-1, self.index.d)
            return xb
        except Exception as ex:
            raise RuntimeError("Index liefert keine zugängliche xb-Matrix (kein Flat-Index?).") from ex

    @staticmethod
    def _apply_filters(candidates: Sequence[int], meta: List[Dict[str, Any]], flt: Optional[Dict[str, Any]]) -> List[int]:
        if not flt:
            return list(candidates)
        def norm(x: Any) -> Any:
            if isinstance(x, str):
                return x.strip().casefold()
            return x
        def match(m: Dict[str, Any]) -> bool:
            for k, want in flt.items():
                have = m.get(k)
                # Fehlt die Persona, behandle sie als 'all' (legacy-kompatibel)
                if k == "persona" and (have is None or (isinstance(have, str) and not have.strip())):
                    have = "all"
                if isinstance(want, (list, tuple, set)):
                    want_norm = {norm(v) for v in want}
                    if norm(have) not in want_norm:
                        return False
                else:
                    if norm(have) != norm(want):
                        return False
            return True
        return [i for i in candidates if match(meta[i])]

    @staticmethod
    def _mmr(
        query_vec: np.ndarray,
        doc_vecs: np.ndarray,
        cand_idx: List[int],
        top_k: int,
        mmr_lambda: float,
    ) -> List[int]:
        """
        Maximal Marginal Relevance (greedy).
        """
        if top_k <= 0:
            return []
        q = query_vec.reshape(1, -1).astype("float32")
        D = doc_vecs[cand_idx]
        # Kosinus-Ähnlichkeit
        def normalize(a: np.ndarray) -> np.ndarray:
            n = np.linalg.norm(a, axis=1, keepdims=True) + 1e-12
            return a / n
        qn = normalize(q)
        Dn = normalize(D)
        sim_to_query = (Dn @ qn.T).ravel()

        selected: List[int] = []
        remaining = list(range(len(cand_idx)))
        while remaining and len(selected) < top_k:
            if not selected:
                j = int(np.argmax(sim_to_query[remaining]))
                selected.append(remaining.pop(j))
                continue
            sel_vecs = Dn[selected]
            # max Ähnlichkeit zu bereits gewählten
            sim_to_selected = np.max(Dn[remaining] @ sel_vecs.T, axis=1)
            mmr_score = mmr_lambda * sim_to_query[remaining] - (1 - mmr_lambda) * sim_to_selected
            j = int(np.argmax(mmr_score))
            selected.append(remaining.pop(j))
        return [cand_idx[j] for j in selected]

    def search(
        self,
        query_embedding: Sequence[float],
        top_k: int = 5,
        *,
        prefetch_k: Optional[int] = None,
        filters: Optional[Dict[str, Any]] = None,
        use_mmr: bool = True,
        mmr_lambda: float = 0.5,
    ) -> List[Dict[str, Any]]:
        """
        Retrieval mit optionalen Metadaten-Filtern und MMR-Diversifikation.
        filters: z.B. {"persona": "Altman", "category": ["policy","ethics"], "format": "quote", "language": "de", "intent_class": "none"}
        """
        if self.index is None:
            raise RuntimeError("Index ist nicht geladen")
        q = np.asarray(query_embedding, dtype="float32").reshape(1, -1)
        if q.shape[1] != self.index.d:
            raise ValueError(f"Query dimensionality mismatch: got {q.shape[1]}, expected {self.index.d}")

        # großzügig vorziehen, dann filtern
        if prefetch_k is None:
            prefetch_k = max(100, top_k * 10)

        D, I = self.index.search(q, prefetch_k)  # L2-Distanzen
        candidates = [i for i in I[0] if i != -1]
        if not candidates:
            return []

        # Filter anwenden
        candidates = self._apply_filters(candidates, self._metadata, filters)
        if not candidates:
            return []

        # ggf. MMR; robust fallback, falls xb nicht zugreifbar ist
        if use_mmr and top_k > 1:
            try:
                xb = self._get_xb()
                chosen = self._mmr(q[0], xb, candidates, top_k, mmr_lambda)
            except Exception:
                # Kein Zugriff auf xb (z.B. FAISS-Build ohne .xb) → einfacher Top-K Fallback
                chosen = candidates[:top_k]
        else:
            chosen = candidates[:top_k]

        out = []
        for idx in chosen[:top_k]:
            out.append({
                "text": self._texts[idx],
                "metadata": self._metadata[idx],
                "score_l2": float(D[0][list(I[0]).index(idx)]) if idx in I[0] else None,
                "index": int(idx),
            })
        return out
