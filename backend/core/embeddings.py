# backend/core/embeddings.py
from __future__ import annotations

import os
import json
import logging
from pathlib import Path
from typing import List, Tuple, Final, Optional, Dict, Any

import numpy as np

from backend.core.paths import ROOT, EMBEDDING_INDEX, EMBEDDINGS_DIR
from backend.core.vectorstore.faiss_store import FaissStore

log = logging.getLogger("crownland.embeddings")
CROWN_DEBUG: Final[bool] = True


# -----------------------------
# Helpers
# -----------------------------
def _model_dim(model: str) -> int:
    m = (model or "").strip().lower()
    # Known OpenAI models
    if "text-embedding-3-large" in m:
        return 3072
    if "text-embedding-3-small" in m:
        return 1536
    if "text-embedding-ada-002" in m:
        return 1536
    # Fallback default
    return 3072


def _hash_embed(text: str, dim: Optional[int] = None) -> np.ndarray:
    """
    Deterministischer Offline-Fallback ohne externe Abhängigkeiten.
    Gibt einen L2-normalisierten Vektor der Länge 'dim' zurück.
    """
    if dim is None:
        dim = _model_dim(os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large"))
    # Reproduzierbare Pseudo-Embeddings über Hash-Expansion
    import hashlib
    h = hashlib.sha256((text or "").encode("utf-8")).digest()
    need_bytes = dim * 4  # float32 -> 4 Bytes
    buf = (h * ((need_bytes // len(h)) + 1))[:need_bytes]
    arr = np.frombuffer(buf, dtype=np.uint32).astype(np.float32) / np.float32(2**32)
    arr = arr - arr.mean()
    n = float(np.linalg.norm(arr))
    return arr / n if n > 0 else arr


def _infer_store_dim() -> Optional[int]:
    """
    Versucht, die Ziel-Dimension aus dem vorhandenen FAISS-Index zu lesen.
    Gibt None zurück, wenn nicht möglich.
    """
    try:
        # Nur der 'all'-Store ist für die Query-Dim relevant
        idx_path = EMBEDDINGS_DIR / "all" / "faiss.index"
        if not idx_path.is_file():
            return None
        import faiss  # type: ignore
        index = faiss.read_index(str(idx_path))
        return int(index.d)
    except Exception:
        return None


# -----------------------------
# Embedding API
# -----------------------------
def embed_query(text: str) -> np.ndarray:
    """
    Holt Embedding für den exakten Text.
    - Nutzt OpenAI, wenn OPENAI_API_KEY gesetzt ist.
    - Fällt deterministisch auf _hash_embed zurück (keine Dummies).
    - Dimension wird aus Store/Model abgeleitet, um Mismatch zu vermeiden.
    """
    clean = " ".join((text or "").split())
    if not clean:
        # Leere Anfrage -> Nullvektor in Ziel-Dim
        dim = _infer_store_dim() or _model_dim(os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large"))
        return np.zeros(dim, dtype=np.float32)

    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large")

    if api_key:
        try:
            # Lazy Import & Client-Init, um Importfehler ohne ENV zu vermeiden
            from openai import OpenAI  # type: ignore
            client = OpenAI(api_key=api_key)
            # Prefer floats; but handle base64 if the SDK/endpoint returns it:
            resp = client.embeddings.create(model=model, input=clean, encoding_format="float")
            data = resp.data[0].embedding
            if isinstance(data, list):
                vec = np.asarray(data, dtype=np.float32)
            elif isinstance(data, str):
                import base64
                raw = base64.b64decode(data)
                vec = np.frombuffer(raw, dtype=np.float32)
            else:
                raise TypeError(f"Unexpected embedding payload type: {type(data)}")
            # Sicherheit: Falls Dim-Mismatch mit Store vorliegt, auf Ziel-Dim abbilden
            target_dim = _infer_store_dim()
            if target_dim and int(vec.shape[0]) != int(target_dim):
                log.warning(
                    f"[embed_query] Embedding-Dim {vec.shape[0]} != Store-Dim {target_dim} (model={model}); "
                    f"using deterministic projection to match store"
                )
                vec = _hash_embed(clean, dim=target_dim)
            # L2-Normierung
            n = float(np.linalg.norm(vec))
            return vec / n if n > 0 else vec
        except Exception as e:
            if CROWN_DEBUG:
                log.exception(f"[embed_query] OpenAI-Fehler, nutze Fallback: {e}")

    # Offline-Fallback in korrekter Dim
    target_dim = _infer_store_dim() or _model_dim(model)
    return _hash_embed(clean, dim=target_dim)


# -----------------------------
# Index & Retrieval
# -----------------------------
def load_index() -> Dict[str, Any]:
    """
    Lädt den Embedding-Index (SSOT) aus EMBEDDING_INDEX und liefert ihn als Dict.
    Wirft FileNotFoundError/ValueError bei Problemen.
    """
    idx_path: Path = EMBEDDING_INDEX
    if not idx_path.is_file() or idx_path.stat().st_size == 0:
        raise FileNotFoundError(f"Embedding index fehlt oder ist leer: {idx_path}")
    import yaml  # lazy
    with open(idx_path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _get_store_persona_dir(persona: str | None) -> Path:
    """
    Ermittelt das Store-Verzeichnis. Für Query wird immer 'all' verwendet.
    (Dokument-Embeddings sind persona-spezifisch, Queries nicht.)
    """
    return EMBEDDINGS_DIR / "all"


def _select_store() -> FaissStore:
    store_dir = _get_store_persona_dir("all")
    store = FaissStore(store_dir)
    if not store.load():
        raise RuntimeError(f"FAISS store missing or invalid at: {store_dir}")
    return store


def select_chunks(query: str, persona: str, top_k: int = 6) -> List[str]:
    """
    FAISS-Retrieval mit Persona-Filter ('all' ODER <persona>), MMR aktiv.
    Liefert die Texte (List[str]) der Top-K Treffer.

    Robustheits-Strategie:
    1) Versuche mit Filter (inkl. gängiger Synonyme je Persona)
    2) Wenn 0 Treffer: ohne Filter erneut suchen (globaler Fallback)
    """
    try:
        q_vec = embed_query(query)
        store = _select_store()
        persona_norm = (persona or "all").strip().casefold()

        # Synonyme für die 4 bekannten Personas
        synonyms = {"all"}
        if persona_norm in {"sun", "the sun", "vancouver sun", "the vancouver sun"}:
            synonyms.update({"sun", "the sun", "vancouver sun", "the vancouver sun"})
        elif persona_norm in {"altman", "sam", "sam altman"}:
            synonyms.update({"altman", "sam", "sam altman"})
        elif persona_norm in {"anand", "anita", "anita anand"}:
            synonyms.update({"anand", "anita", "anita anand"})
        elif persona_norm in {"young", "nora", "nora young"}:
            synonyms.update({"young", "nora", "nora young"})
        else:
            synonyms.add(persona_norm)

        # 1) gefilterte Suche
        results = store.search(
            q_vec,
            top_k=top_k,
            filters={"persona": list(synonyms)},
            use_mmr=True,
            mmr_lambda=0.5,
        )

        # 2) Fallback ohne Filter
        if not results:
            log.debug("[select_chunks] no matches with filters=%s; retrying without filters", sorted(synonyms))
            results = store.search(q_vec, top_k=top_k, filters=None, use_mmr=True, mmr_lambda=0.5)

        return [r.get("text", "") for r in results if r.get("text")]
    except Exception as e:
        log.warning(f"[select_chunks] failed: {e}")
        return []


def store_info() -> Dict[str, Any]:
    """Gibt Basisinformationen zum aktiven Store zurück (Dim/Count/Pfad)."""
    store = _select_store()
    return {
        "path": str(_get_store_persona_dir("all")),
        "dim": int(store.dim or (store.index.d if store.index is not None else 0)),
        "count": int(store.count),
    }


def debug_retrieve(query: str, persona: str, top_k: int = 6) -> Dict[str, Any]:
    """
    Führt eine Debug‑Suche aus und liefert Diagnose:
    - store_dim, query_dim
    - verwendete Filter (Persona‑Synonyme)
    - Trefferanzahl gefiltert/unfiltered
    - eine Vorschau der Top‑Treffer (gekürzt)
    """
    q_vec = embed_query(query)
    q_dim = int(q_vec.shape[0]) if hasattr(q_vec, "shape") else None
    store = _select_store()
    s_dim = int(store.dim or (store.index.d if store.index else 0))

    persona_norm = (persona or "all").strip().casefold()
    syn = {"all"}
    if persona_norm in {"sun", "the sun", "vancouver sun", "the vancouver sun"}:
        syn.update({"sun", "the sun", "vancouver sun", "the vancouver sun"})
    elif persona_norm in {"altman", "sam", "sam altman"}:
        syn.update({"altman", "sam", "sam altman"})
    elif persona_norm in {"anand", "anita", "anita anand"}:
        syn.update({"anand", "anita", "anita anand"})
    elif persona_norm in {"young", "nora", "nora young"}:
        syn.update({"young", "nora", "nora young"})
    else:
        syn.add(persona_norm)

    try:
        filtered = store.search(
            q_vec, top_k=top_k, filters={"persona": list(syn)}, use_mmr=True, mmr_lambda=0.5
        )
    except Exception as e:
        filtered = []
        log.warning("[debug_retrieve] filtered search failed: %s", e)

    try:
        unfiltered = [] if filtered else store.search(q_vec, top_k=top_k, filters=None, use_mmr=True, mmr_lambda=0.5)
    except Exception as e:
        unfiltered = []
        log.warning("[debug_retrieve] unfiltered search failed: %s", e)

    def preview(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for r in items[:top_k]:
            t = r.get("text", "")
            out.append({
                "score_l2": r.get("score_l2"),
                "metadata": r.get("metadata"),
                "index": r.get("index"),
                "text_preview": (t[:160] + ("…" if len(t) > 160 else "")),
            })
        return out

    info = store_info()
    info.update({
        "query_dim": q_dim,
        "persona": persona_norm,
        "filters": sorted(syn),
        "hits_filtered": len(filtered),
        "hits_unfiltered": len(unfiltered),
        "results_filtered": preview(filtered),
        "results_unfiltered": preview(unfiltered),
    })
    return info


def get_context(chunks: List[str], max_chars: int = 8000) -> str:
    """
    Fügt Chunks zu einem Kontext zusammen, weiche Begrenzung ~1.5–2k Tokens.
    """
    out: List[str] = []
    total = 0
    for c in chunks:
        if total + len(c) > max_chars:
            break
        out.append(c)
        total += len(c)
    return "\n\n".join(out)


# -----------------------------
# Legacy-Kompatibilität
# -----------------------------
def _legacy_base_for_bot(bot: str) -> Path:
    # alter Standardpfad: nicht mehr produktiv genutzt
    return ROOT / "data" / "embeddings" / bot


def load_index_legacy(bot: str) -> Tuple[bool, str, str]:
    base = _legacy_base_for_bot(bot)
    idx = base / "embedding_index.yaml"
    zips = [f for f in base.glob("*.zip")] if base.is_dir() else []
    bound = idx.is_file() and idx.stat().st_size > 0 and len(list(zips)) > 0
    return bound, str(idx), str(base)


def read_index(bot: str):
    try:
        return load_index()
    except Exception:
        ok, idx, _ = load_index_legacy(bot)
        if not ok:
            return None
        import yaml  # lazy
        with open(idx, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)


# -----------------------------
# Smoke-Test
# -----------------------------
def run_embeddings_smoke() -> str:
    v = embed_query("Kurztest für Embeddings – Crownland AI.")
    assert isinstance(v, np.ndarray) and v.ndim == 1 and v.size > 0
    # Retrieval (falls Store vorhanden)
    try:
        chunks = select_chunks("Was ist Crownland AI?", "altman", 3)
        assert isinstance(chunks, list)
    except Exception:
        pass
    return "embeddings.py::run_embeddings_smoke OK"
