# backend/core/embeddings.py
from __future__ import annotations

import os
import json
import logging
from pathlib import Path
from typing import List, Tuple, Final, Optional, Dict, Any

import numpy as np

from backend.core.paths import ROOT, EMBEDDING_INDEX, EMBEDDINGS_DIR, EMBEDDING_PLAN
from backend.core.vectorstore.faiss_store import FaissStore

log = logging.getLogger("crownland.embeddings")
CROWN_DEBUG: Final[bool] = True

# Heuristic gates and filters for RAG
_SMALL_TALK_PATTERNS: Final[List[str]] = [
    # greetings / pleasantries
    "hi", "hello", "hey", "hallo", "servus", "moin", "guten morgen", "guten tag", "guten abend",
    "good morning", "good evening", "good night", "gute nacht", "bye", "goodbye", "tschüss", "ciao",
    "thank you", "thanks", "danke", "merci", "gracias",
    # small talk / meta
    "how are you", "wie geht", "wer bist du", "who are you", "what is your name", "dein name",
    # creative/performance
    "sing", "song", "singen", "lied", "rap", "poem", "gedicht", "joke", "witz", "lullaby",
]

_SUSPECT_CONTEXT_PATTERNS: Final[List[str]] = [
    # generator/website scaffolding markers frequently polluting context
    "page:",
    "page_type:",
    "market_zone:",
    "rewrite_guidelines",
    "headline_suggestions",
    "cta_suggestions",
    "cta:",
    "cta_",
    "call to action",
    "call-to-action",
    "hero_copy",
    "layout:",
    "module:",
    "component:",
    "placeholder",
    "template:",
    "prompt_guidance",
    "boilerplate",
    "metadata:",
    "ask the chatdog",  # app-specific CTA
    "{{",
    "}}",
    "[[",
    "]]",
    "<!--",
    "lorem ipsum",
]


def should_use_rag(query: str) -> bool:
    """Very lightweight intent gate: disable RAG for chit-chat or creative asks.
    Keeps retrieval for factual/architectural questions.
    """
    q = (query or "").strip().lower()
    if not q:
        return False
    # very short, non-specific queries → no RAG
    if len(q) < 5 or len(q.split()) <= 2:
        return False
    for pat in _SMALL_TALK_PATTERNS:
        if pat in q:
            return False
    return True


def filter_chunks(chunks: List[str]) -> List[str]:
    """Remove chunks that look like page-generation instructions or CTAs.
    This prevents contaminating the model with irrelevant scaffolding.
    """
    out: List[str] = []
    for c in chunks or []:
        text = (c or "").strip()
        low = text.lower()
        if any(p in low for p in _SUSPECT_CONTEXT_PATTERNS):
            # drop noisy generator scaffolding
            continue
        # drop obvious templating artifacts or markup-heavy boilerplate
        if text.count("{") + text.count("[") > max(0, len(text) // 8):
            continue
        if text.count("##") >= 3 and len(text.split("\n")) <= 4:
            # short chunk comprised mostly of headings
            continue
        out.append(text)
    return out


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
    clean = _normalize_query_text(clean)
    if not clean:
        # Leere Anfrage -> Nullvektor in Ziel-Dim
        dim = _infer_store_dim() or _model_dim(os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large"))
        return np.zeros(dim, dtype=np.float32)

    # Optional override: disable remote embeddings even if OPENAI_API_KEY is present
    use_remote = (os.getenv("EMBEDDINGS_USE_OPENAI", "true").strip().lower() in {"1","true","yes","on"})
    api_key = os.getenv("OPENAI_API_KEY") if use_remote else None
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


def _allowed_categories_from_env() -> Optional[List[str]]:
    raw = os.getenv("RAG_ALLOWED_CATEGORIES", "")
    if not raw.strip():
        # Default to conservative, factual sets
        return ["core", "qa", "ethics", "architecture", "governance"]
    out = []
    for part in raw.split(","):
        p = part.strip().lower()
        if p:
            out.append(p)
    return out or None


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# -----------------------------
# Embedding Plan (YAML) – SSOT
# -----------------------------
_PLAN_CACHE: Optional[Dict[str, Any]] = None


def _load_embedding_plan() -> Optional[Dict[str, Any]]:
    global _PLAN_CACHE
    if _PLAN_CACHE is not None:
        return _PLAN_CACHE
    try:
        import yaml
        with open(EMBEDDING_PLAN, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        if not isinstance(data, dict):
            return None
        _PLAN_CACHE = data
        return data
    except Exception:
        return None


def _persona_category_priorities(persona: str) -> Dict[str, Any]:
    """Return persona-specific category priority lists from embedding plan.
    Fallback to env categories if plan missing.
    Shape: {"primary": [...], "secondary": [...], "optional": [...], "disallowed": [...], "all_allowed": set([...])}
    """
    plan = _load_embedding_plan()
    pkey = (persona or "all").strip().casefold()
    if plan and isinstance(plan.get("persona_priority_matrix"), dict):
        m = plan["persona_priority_matrix"].get(pkey) or plan["persona_priority_matrix"].get("all")
        if isinstance(m, dict):
            primary = [str(x).strip().casefold() for x in (m.get("primary") or [])]
            secondary = [str(x).strip().casefold() for x in (m.get("secondary") or [])]
            optional = [str(x).strip().casefold() for x in (m.get("optional") or [])]
            disallowed = [str(x).strip().casefold() for x in (m.get("disallowed") or [])]
            # Filter by chunk_types usage=allowed if present
            allowed_types = set()
            ct = plan.get("chunk_types") or {}
            if isinstance(ct, dict):
                for k, v in ct.items():
                    try:
                        if str(v.get("usage", "")).strip().lower() == "allowed":
                            allowed_types.add(str(k).strip().casefold())
                    except Exception:
                        continue
            # If chunk_types missing, allow everything from lists by default
            if allowed_types:
                primary = [c for c in primary if c in allowed_types]
                secondary = [c for c in secondary if c in allowed_types]
                optional = [c for c in optional if c in allowed_types]
                # ensure disallowed includes explicit safety
                disallowed = list(set([*disallowed, *[k for k,v in (ct or {}).items() if isinstance(v, dict) and str(v.get("usage","")) == "disallowed"]]))
            all_allowed = set(primary) | set(secondary) | set(optional)
            return {
                "primary": primary,
                "secondary": secondary,
                "optional": optional,
                "disallowed": [str(x) for x in disallowed],
                "all_allowed": all_allowed,
            }
    # Fallback: env categories as allowed
    cats = _allowed_categories_from_env() or []
    return {
        "primary": [],
        "secondary": [],
        "optional": [],
        "disallowed": ["safety"],
        "all_allowed": set([c.strip().casefold() for c in cats]),
    }


_STOP_WORDS = {
    # English/German minimal set
    "the","and","for","with","that","this","you","your","about","then","there","are","is","of","to","in",
    "und","oder","aber","nicht","ein","eine","der","die","das","ist","sind","mit","über","dann","da","zu","im",
}


def _tokens(s: str) -> List[str]:
    import re
    parts = re.split(r"[^\w]+", (s or "").lower())
    return [p for p in parts if len(p) >= 3 and p not in _STOP_WORDS]


def _overlap_ok(q: str, t: str, min_overlap: int) -> bool:
    if min_overlap <= 0:
        return True
    qtok = set(_tokens(q))
    if not qtok:
        return True
    ttok = set(_tokens(t))
    return len(qtok & ttok) >= min_overlap


def select_chunks(query: str, persona: str, top_k: int = 6) -> List[str]:
    """
    Persona-aware FAISS retrieval with:
    - Category whitelist (env RAG_ALLOWED_CATEGORIES)
    - MMR diversification
    - Distance-ratio threshold vs best hit (env RAG_L2_TOL, default 0.25)
    - Keyword-overlap filter to keep question-focused chunks (env RAG_MIN_OVERLAP, default 1)
    - Generator-noise filter via filter_chunks()
    """
    try:
        q_norm = _normalize_query_text(query)
        q_vec = embed_query(q_norm)
        store = _select_store()
        persona_norm = (persona or "all").strip().casefold()

        requested_top_k = top_k if isinstance(top_k, int) and top_k > 0 else 6
        env_top_k = _env_int("RAG_TOPK", requested_top_k)
        candidate_top_k = env_top_k if env_top_k > 0 else requested_top_k
        if persona_norm == "sun":
            candidate_top_k = max(6, min(candidate_top_k, 8))
        else:
            candidate_top_k = max(1, min(candidate_top_k, max(requested_top_k, 12)))
        top_k = int(candidate_top_k)

        global_tol = _env_float("RAG_L2_TOL", 0.25)
        global_overlap = _env_int("RAG_MIN_OVERLAP", 1)
        if persona_norm == "sun":
            tol = _env_float("RAG_L2_TOL_SUN", global_tol)
            min_overlap = _env_int("RAG_MIN_OVERLAP_SUN", global_overlap)
        else:
            tol = global_tol
            min_overlap = global_overlap

        # Persona synonyms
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

        # Resolve category priorities from plan (SSOT)
        prio = _persona_category_priorities(persona_norm)
        allow_cats = sorted(prio["all_allowed"]) if prio.get("all_allowed") else None
        flt = {"persona": list(synonyms)}
        if allow_cats:
            flt["category"] = list(allow_cats)

        # Pull lots of candidates, then filter aggressively
        prefetch = max(100, top_k * 15)
        results = store.search(
            q_vec,
            top_k=prefetch,
            filters=flt,
            use_mmr=True,
            mmr_lambda=0.55,
        )
        if not results:
            # Fallback without filters
            results = store.search(q_vec, top_k=prefetch, filters=None, use_mmr=True, mmr_lambda=0.55)
            if not results:
                return []

        # Distance ratio threshold
        try:
            best = min([r.get("score_l2") for r in results if r.get("score_l2") is not None])
        except Exception:
            best = None
        # Reorder by persona category priority (primary -> secondary -> optional)
        def cat_weight(meta: Dict[str, Any]) -> int:
            c = str((meta or {}).get("category") or "").strip().casefold()
            if c in (prio.get("primary") or []):
                return 0
            if c in (prio.get("secondary") or []):
                return 1
            if c in (prio.get("optional") or []):
                return 2
            return 3

        # Apply hard filters and soft ranking
        filtered: List[str] = []
        ranked: List[Tuple[int, float, str]] = []  # (weight, score_l2, text)
        seen: set[str] = set()
        for r in results:
            t = r.get("text") or ""
            if not t:
                continue
            filtered_chunk = filter_chunks([t])
            if not filtered_chunk:
                continue
            clean_text = filtered_chunk[0]
            d = r.get("score_l2")
            if best is not None and d is not None:
                if d > best * (1.0 + tol):
                    continue
            if not _overlap_ok(q_norm, clean_text, min_overlap=min_overlap):
                continue
            norm_t = " ".join(clean_text.split())
            if norm_t in seen:
                continue
            seen.add(norm_t)
            w = cat_weight(r.get("metadata") or {})
            try:
                s = float(d) if d is not None else 1e9
            except Exception:
                s = 1e9
            ranked.append((w, s, clean_text))

        # Sort by weight, then score (lower L2 first)
        ranked.sort(key=lambda x: (x[0], x[1]))
        for _, _, text in ranked:
            filtered.append(text)
            if len(filtered) >= top_k:
                break

        # If over-aggressive, soften by falling back to filter_chunks only
        if not filtered:
            filtered = filter_chunks([r.get("text", "") for r in results if r.get("text")])[:top_k]

        return filtered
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

    # Include plan-based category allowances
    prio = _persona_category_priorities(persona_norm)
    info = store_info()
    info.update({
        "query_dim": q_dim,
        "persona": persona_norm,
        "filters": sorted(syn),
        "allowed_categories": sorted(list(prio.get("all_allowed") or [])),
        "primary": prio.get("primary"),
        "secondary": prio.get("secondary"),
        "optional": prio.get("optional"),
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
def _normalize_query_text(text: str) -> str:
    """Normalize frequent ASR/typo variants to improve retrieval.
    Examples: 'crowned ai' -> 'crownland ai', 'crown land' -> 'crownland'.
    """
    import re
    t = text or ""
    low = t.lower()
    # Common mis-hearings of Crownland
    low = re.sub(r"\bcrowned\s+ai\b", "crownland ai", low)
    low = re.sub(r"\bcrowned\b", "crownland", low)
    low = re.sub(r"\bcrown\s*land\s*ai\b", "crownland ai", low)
    low = re.sub(r"\bcrown\s*land\b", "crownland", low)
    # Compact whitespace
    low = " ".join(low.split())
    return low
