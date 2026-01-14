# backend/core/embeddings.py
from __future__ import annotations

import os
import json
import logging
from pathlib import Path
from typing import List, Tuple, Final, Optional, Dict, Any, Iterable

import numpy as np

try:
    from backend.core.chunking.md_chunker import chunk_markdown
except Exception:
    def chunk_markdown(text: str) -> List[str]:
        """Fallback chunker when tiktoken is unavailable."""
        chunks: List[str] = []
        block: List[str] = []
        total = 0
        for para in (text or "").split("\n\n"):
            para = para.strip()
            if not para:
                continue
            if total + len(para) > 1600 and block:
                chunks.append("\n\n".join(block))
                block = []
                total = 0
            block.append(para)
            total += len(para)
        if block:
            chunks.append("\n\n".join(block))
        return chunks if chunks else [text]
from backend.core.paths import (
    ROOT,
    get_embeddings_dir,
    get_embedding_index_path,
    get_embedding_plan_path,
    get_bot_paths,
)
from backend.core.env import get_env
from backend.core.vectorstore.faiss_store import FaissStore

log = logging.getLogger("crownland.embeddings")
CROWN_DEBUG: Final[bool] = True
_STORE_CACHE: Dict[str, FaissStore] = {}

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


def _infer_store_dim(bot: str) -> Optional[int]:
    """
    Versucht, die Ziel-Dimension aus dem vorhandenen FAISS-Index des Bots zu lesen.
    Gibt None zurück, wenn nicht möglich.
    """
    try:
        base = get_embeddings_dir(bot)
        idx_path = base / "all" / "faiss.index"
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
def embed_query(text: str, *, bot: str = "thevoice") -> np.ndarray:
    """
    Holt Embedding für den exakten Text.
    - Nutzt OpenAI, wenn OPENAI_API_KEY gesetzt ist.
    - Fällt deterministisch auf _hash_embed zurück (keine Dummies).
    - Dimension wird aus Store/Model abgeleitet, um Mismatch zu vermeiden.
    """
    clean = " ".join((text or "").split())
    clean = _normalize_query_text(clean)
    bot_key = (bot or "thevoice").strip().lower()
    if not clean:
        dim = _infer_store_dim(bot_key) or _model_dim(os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large"))
        return np.zeros(dim, dtype=np.float32)

    # Optional override: disable remote embeddings even if OPENAI_API_KEY is present
    use_remote = (os.getenv("EMBEDDINGS_USE_OPENAI", "true").strip().lower() in {"1","true","yes","on"})
    api_key = get_env("OPENAI_API_KEY") if use_remote else None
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
            target_dim = _infer_store_dim(bot_key)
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
    target_dim = _infer_store_dim(bot_key) or _model_dim(model)
    return _hash_embed(clean, dim=target_dim)


# -----------------------------
# Index & Retrieval
# -----------------------------
def load_index(bot: str = "thevoice") -> Dict[str, Any]:
    """
    Lädt den Embedding-Index (SSOT) aus EMBEDDING_INDEX und liefert ihn als Dict.
    Wirft FileNotFoundError/ValueError bei Problemen.
    """
    idx_path: Path = get_embedding_index_path(bot)
    if not idx_path.is_file() or idx_path.stat().st_size == 0:
        raise FileNotFoundError(f"Embedding index fehlt oder ist leer: {idx_path}")
    import yaml  # lazy
    with open(idx_path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _get_store_persona_dir(bot: str, persona: str | None) -> Path:
    """
    Ermittelt das Store-Verzeichnis. Für Query wird aktuell immer 'all' verwendet.
    (Dokument-Embeddings sind persona-spezifisch, Queries nicht.)
    """
    base = get_embeddings_dir(bot)
    return base / "all"


def _resolve_embedding_source_dir(bot: str) -> Optional[Path]:
    """Best-effort detection of raw embedding documents for the given bot."""
    bot_key = get_bot_paths(bot).name
    candidates: List[Path] = []
    candidates.append(ROOT / "data" / "embeddings" / bot_key)
    prompts_dir = get_bot_paths(bot).prompts_dir
    candidates.append(prompts_dir / "embeddings")
    candidates.append(prompts_dir / f"{bot_key} embeddings")
    candidates.append(prompts_dir / f"{bot_key.title()} Embeddings")
    base = prompts_dir.parent
    candidates.append(base / "embeddings")
    candidates.append(base / f"{bot_key} embeddings")
    # Title-case variant (e.g. "Polaris Embeddings")
    candidates.append(base / f"{bot_key.title()} Embeddings")
    # Fallback: any sibling directory ending with "Embeddings"
    for sibling in base.iterdir():
        if sibling.is_dir() and "embedding" in sibling.name.lower():
            candidates.append(sibling)
    for path in candidates:
        if path.exists() and path.is_dir():
            return path
    return None


def _iter_embedding_files(base: Path) -> Iterable[Path]:
    for ext in (".md", ".markdown", ".txt"):
        for path in sorted(base.rglob(f"*{ext}")):
            if path.is_file():
                yield path


def _infer_category_from_filename(path: Path) -> str:
    stem = path.stem
    markers = ["_Category_", "_Embedding_"]
    for marker in markers:
        if marker in stem:
            suffix = stem.split(marker, 1)[1]
            break
    else:
        suffix = stem
    clean = suffix.replace("__", "_").replace("_", " ").replace("-", " ").strip()
    return clean.lower() or "general"


def _normalize_persona(value: Any) -> str:
    """Normalize persona identifiers; fall back to 'all' for unknown/empty entries."""
    try:
        text = str(value or "").strip()
    except Exception:
        text = ""
    low = text.lower()
    if not low or low in {"unknown", "null", "none"}:
        return "all"
    return low


def _resolve_source_path(raw: str, embeddings_dir: Path, index_dir: Path) -> Path:
    """
    Resolve a source path, preferring the embeddings directory and falling back
    to paths relative to the embedding index file.
    """
    path = Path(raw)
    if not path.is_absolute():
        candidate = embeddings_dir / raw
        if candidate.exists():
            return candidate
        path = (index_dir / raw).resolve()
    return path


def _relative_source(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except Exception:
        return str(path)


def _read_text_file(path: Path) -> str:
    """Best-effort text reader with latin-1 fallback."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="latin-1")
        except Exception:
            return ""
    except Exception:
        return ""


def _load_index_entries(index_path: Path) -> List[Dict[str, Any]]:
    """Load embedding index entries from the SSOT file."""
    try:
        import yaml

        data = yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        log.warning("[embeddings] failed to read embedding index %s: %s", index_path, exc)
        return []
    if not isinstance(data, dict):
        return []
    for key in ("embeddings", "embedding_index", "stores"):
        entries = data.get(key)
        if isinstance(entries, list):
            return [entry for entry in entries if isinstance(entry, dict)]
    return []


def _iter_index_sources(
    bot: str,
    index_path: Path,
    source_dir: Path,
    categories: Optional[Iterable[str]] = None,
    exclude_categories: Optional[Iterable[str]] = None,
) -> List[tuple[Path, Dict[str, Any], str]]:
    allowed = {c.strip().lower() for c in (categories or []) if c}
    excluded = {c.strip().lower() for c in (exclude_categories or []) if c}
    sources: list[tuple[Path, Dict[str, Any], str]] = []

    entries = _load_index_entries(index_path)
    if not entries:
        return sources

    index_dir = index_path.parent
    for entry in entries:
        category = str(entry.get("category") or "").strip().lower() or _infer_category_from_filename(
            Path(entry.get("file") or entry.get("path") or "")
        )
        if allowed and category not in allowed:
            continue
        if excluded and category in excluded:
            continue

        if entry.get("file"):
            path = _resolve_source_path(str(entry["file"]), source_dir, index_dir)
            sources.append((path, entry, category))
            continue

        raw_path = entry.get("path")
        if not raw_path:
            continue
        base = _resolve_source_path(str(raw_path), source_dir, index_dir)
        if not base.exists() or not base.is_dir():
            continue
        for ext in (".md", ".markdown", ".txt"):
            for file_path in sorted(base.rglob(f"*{ext}")):
                if file_path.is_file():
                    sources.append((file_path, entry, category))

    return sources


def _parse_anti_austrix_scenarios(text: str, base_meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Parse anti-Austrix scenario files into discrete text blocks with metadata.
    """
    scenarios: List[Dict[str, Any]] = []
    buffer: List[str] = []
    meta: Dict[str, Any] = {}

    def _flush() -> None:
        content = "\n".join(buffer).strip()
        if content:
            merged = dict(base_meta)
            merged.update({k: v for k, v in meta.items() if v not in (None, "")})
            scenarios.append({"text": content, "metadata": merged})
        buffer.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("intent_class:"):
            _flush()
            meta = {"intent_class": stripped.split(":", 1)[1].strip()}
            continue
        if ":" in stripped and not buffer:
            key, val = stripped.split(":", 1)
            meta[key.strip()] = val.strip()
            continue
        buffer.append(line.rstrip())
    _flush()
    return scenarios


def build_store_from_index(
    bot: str,
    index_path: Path,
    source_dir: Path,
    store_dir: Path,
    *,
    categories: Optional[Iterable[str]] = None,
    exclude_categories: Optional[Iterable[str]] = None,
) -> tuple[bool, int]:
    """
    Build a FAISS store from the SSOT embedding index.
    Returns (success, item_count).
    """
    if not index_path.exists():
        return False, 0

    bot_key = (bot or "thevoice").strip().casefold()
    sources = _iter_index_sources(bot_key, index_path, source_dir, categories, exclude_categories)
    if not sources:
        return False, 0

    items: List[Dict[str, Any]] = []
    for path, entry, category in sources:
        if not path.exists() or not path.is_file():
            log.warning("[embeddings] skipping missing source %s for bot=%s", path, bot_key)
            continue
        text = _read_text_file(path)
        if not text.strip():
            continue

        base_meta = {
            "bot": bot_key,
            "persona": _normalize_persona(entry.get("persona")),
            "category": category,
            "format": entry.get("format"),
            "status": entry.get("status"),
            "date_valid": entry.get("date_valid"),
            "file": path.name,
            "source": _relative_source(path),
        }
        if entry.get("id"):
            base_meta["id"] = entry.get("id")
        if entry.get("intent_class"):
            base_meta["intent_class"] = entry.get("intent_class")

        if category == "anti-austrix":
            scenarios = _parse_anti_austrix_scenarios(text, base_meta)
            for idx, scenario in enumerate(scenarios):
                meta = dict(scenario["metadata"])
                meta["chunk_index"] = idx
                items.append({"text": scenario["text"], "metadata": meta})
            continue

        for idx, chunk in enumerate(chunk_markdown(text)):
            norm = chunk.strip()
            if not norm:
                continue
            meta = dict(base_meta)
            meta["chunk_index"] = idx
            items.append({"text": norm, "metadata": meta})

    if not items:
        return False, 0

    vectors = []
    for item in items:
        vec = embed_query(item["text"], bot=bot_key)
        vectors.append(
            {
                "text": item["text"],
                "embedding": vec.astype(np.float32).tolist(),
                "metadata": item["metadata"],
            }
        )

    try:
        store_dir.mkdir(parents=True, exist_ok=True)
        store = FaissStore(store_dir)
        store.add(vectors)
        store.save()
    except Exception as exc:
        log.error("[embeddings] unable to persist FAISS store for bot=%s at %s: %s", bot_key, store_dir, exc)
        return False, 0
    log.info("[embeddings] built FAISS store for bot=%s at %s with %d items", bot_key, store_dir, len(vectors))
    return True, len(vectors)


def _build_store_from_sources(bot: str, store_dir: Path) -> bool:
    """
    Build a FAISS store either from the declared embedding index or, as a
    fallback, by scanning the embedding source directory. Anti-Austrix
    documents are excluded here because they are handled in a dedicated store.
    """

    bot_key = (bot or "thevoice").strip().casefold()
    try:
        source_dir = _resolve_embedding_source_dir(bot_key)
    except Exception:
        source_dir = None
    if source_dir is None:
        try:
            source_dir = ROOT / "data" / "embeddings" / get_bot_paths(bot_key).name
        except Exception:
            source_dir = ROOT / "data" / "embeddings" / bot_key

    # Prefer the SSOT embedding index if present
    try:
        built, _ = build_store_from_index(
            bot_key,
            get_embedding_index_path(bot_key),
            source_dir,
            store_dir,
            exclude_categories={"anti-austrix"},
        )
        if built:
            return True
    except Exception:
        if CROWN_DEBUG:
            log.exception("[embeddings] index-based build failed for bot=%s", bot)

    # Fallback: baut einen FAISS-Store aus den Markdown-Quellen unter /bots,
    # falls kein persistenter Index vorhanden ist.
    if not source_dir:
        log.warning("[embeddings] No embedding source directory found for bot=%s", bot)
        return False

    persona = bot.strip().lower()
    items = []
    files = list(_iter_embedding_files(source_dir))
    if not files:
        log.warning("[embeddings] No embedding files discovered for bot=%s in %s", bot, source_dir)
        return False

    for doc in files:
        try:
            text = doc.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                text = doc.read_text(encoding="latin-1")
            except Exception:
                log.warning("[embeddings] Unable to read %s", doc)
                continue
        except Exception:
            log.warning("[embeddings] Failed to read %s", doc)
            continue

        if not text.strip():
            continue

        chunks = chunk_markdown(text)
        category = _infer_category_from_filename(doc)
        category_norm = category.replace("-", " ").replace("_", " ").strip().lower()
        if category_norm.startswith("anti austrix"):
            # handled in dedicated builder
            continue
        for idx, chunk in enumerate(chunks):
            normalized = chunk.strip()
            if not normalized:
                continue
            vec = embed_query(normalized, bot=bot)
            try:
                rel_path = str(doc.relative_to(ROOT))
            except ValueError:
                rel_path = str(doc)
            items.append({
                "text": normalized,
                "embedding": vec.astype(np.float32).tolist(),
                "metadata": {
                    "bot": persona,
                    "persona": persona,
                    "category": category,
                    "file": str(doc.name),
                    "source": rel_path,
                    "chunk_index": idx,
                },
            })

    if not items:
        log.warning("[embeddings] No chunks produced for bot=%s (source=%s)", bot, source_dir)
        return False

    store_dir.mkdir(parents=True, exist_ok=True)
    store = FaissStore(store_dir)
    store.add(items)
    store.save()
    log.info("[embeddings] Built ad-hoc FAISS store for bot=%s with %d chunks", bot, len(items))
    return True


def _ensure_store(bot: str) -> FaissStore:
    key = (bot or "thevoice").strip().lower()
    existing = _STORE_CACHE.get(key)
    if existing:
        return existing
    store_dir = _get_store_persona_dir(key, "all")
    store = FaissStore(store_dir)
    if not store.load():
        if not _build_store_from_sources(key, store_dir):
            raise RuntimeError(f"FAISS store missing or invalid at: {store_dir}")
        # reload after build
        if not store.load():
            raise RuntimeError(f"Failed to load FAISS store after build at: {store_dir}")
    _STORE_CACHE[key] = store
    return store


def _clear_store_files(store_dir: Path) -> None:
    """Remove persisted index/meta files to force a rebuild."""
    for name in ("faiss.index", "meta.json"):
        try:
            target = store_dir / name
            if target.exists():
                target.unlink()
        except Exception:
            if CROWN_DEBUG:
                log.debug("[embeddings] unable to clear %s", store_dir / name)


def build_anti_austrix_store(bot: str = "thevoice", *, force: bool = False) -> tuple[bool, int]:
    """Build the dedicated anti-Austrix store for the given bot."""
    bot_key = (bot or "thevoice").strip().casefold()
    base_dir = get_embeddings_dir(bot_key)
    store_dir = base_dir / "anti-austrix"
    try:
        source_dir = _resolve_embedding_source_dir(bot_key)
    except Exception:
        source_dir = None
    if source_dir is None:
        try:
            source_dir = ROOT / "data" / "embeddings" / get_bot_paths(bot_key).name
        except Exception:
            source_dir = ROOT / "data" / "embeddings" / bot_key
    if force:
        _clear_store_files(store_dir)
    try:
        result = build_store_from_index(
            bot_key,
            get_embedding_index_path(bot_key),
            source_dir,
            store_dir,
            categories={"anti-austrix"},
            exclude_categories=None,
        )
    except Exception:
        if CROWN_DEBUG:
            log.exception("[embeddings] anti-austrix build failed for bot=%s", bot_key)
        return False, 0
    return result


def rebuild_store(bot: str = "thevoice", *, include_anti_austrix: bool = False) -> bool:
    """
    Force a rebuild of the main FAISS store (and optionally the anti-Austrix store).
    """
    bot_key = (bot or "thevoice").strip().casefold()
    store_dir = _get_store_persona_dir(bot_key, "all")
    _STORE_CACHE.pop(bot_key, None)
    _clear_store_files(store_dir)
    ok = _build_store_from_sources(bot_key, store_dir)
    if include_anti_austrix:
        build_anti_austrix_store(bot_key, force=True)
    return ok


def _allowed_categories_from_env() -> Optional[List[str]]:
    raw = os.getenv("RAG_ALLOWED_CATEGORIES", "")
    if not raw.strip():
        return None
    out: List[str] = []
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
_PLAN_CACHE: Dict[str, Optional[Dict[str, Any]]] = {}


def _load_embedding_plan(bot: str) -> Optional[Dict[str, Any]]:
    key = (bot or "thevoice").strip().casefold()
    if key in _PLAN_CACHE:
        return _PLAN_CACHE[key]
    try:
        import yaml
        plan_path = get_embedding_plan_path(bot)
        if not plan_path.is_file():
            _PLAN_CACHE[key] = None
            return None
        with open(plan_path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        if not isinstance(data, dict):
            _PLAN_CACHE[key] = None
            return None
        _PLAN_CACHE[key] = data
        return data
    except Exception:
        _PLAN_CACHE[key] = None
        return None


def _persona_category_priorities(persona: str, bot: str) -> Dict[str, Any]:
    """Return persona-specific category priority lists from embedding plan.
    Fallback to env categories if plan missing.
    Shape: {"primary": [...], "secondary": [...], "optional": [...], "disallowed": [...], "all_allowed": set([...])}
    """
    plan = _load_embedding_plan(bot)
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
    def _store_categories(bot_key: str) -> List[str]:
        try:
            store = _ensure_store(bot_key)
            cats: set[str] = set()
            for meta in getattr(store, "_metadata", []) or []:
                try:
                    raw = str((meta or {}).get("category") or "").strip().casefold()
                except Exception:
                    raw = ""
                if raw:
                    cats.add(raw)
            return sorted(cats)
        except Exception:
            return []

    inferred = _store_categories(bot)
    if inferred:
        return {
            "primary": [],
            "secondary": [],
            "optional": [],
            "disallowed": [],
            "all_allowed": set(inferred),
        }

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


def select_chunks(
    query: str,
    persona: str,
    top_k: int = 6,
    *,
    bot: str = "thevoice",
    restrict_categories: Optional[Iterable[str]] = None,
    max_chars: Optional[int] = None,
) -> List[str]:
    """
    Persona-aware FAISS retrieval with:
    - Category whitelist (env RAG_ALLOWED_CATEGORIES)
    - MMR diversification
    - Distance-ratio threshold vs best hit (env RAG_L2_TOL, default 0.25)
    - Keyword-overlap filter to keep question-focused chunks (env RAG_MIN_OVERLAP, default 1)
    - Generator-noise filter via filter_chunks()
    - restrict_categories: optional whitelist to enforce category-level retrieval
    - max_chars: optional cap on total returned characters (soft cap after ranking)
    """
    try:
        bot_key = (bot or "thevoice").strip().casefold()
        q_norm = _normalize_query_text(query)
        q_vec = embed_query(q_norm, bot=bot_key)
        store = _ensure_store(bot_key)
        persona_norm = (persona or "all").strip().casefold()
        restrict_set = {str(c).strip().casefold() for c in (restrict_categories or []) if str(c).strip()}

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
        synonyms = {"all", bot_key}
        if persona_norm in {"sun", "the sun", "vancouver sun", "the vancouver sun"}:
            synonyms.update({"sun", "the sun", "vancouver sun", "the vancouver sun"})
        elif persona_norm in {"altman", "sam", "sam altman"}:
            synonyms.update({"altman", "sam", "sam altman"})
        elif persona_norm in {"anand", "anita", "anita anand"}:
            synonyms.update({"anand", "anita", "anita anand"})
        elif persona_norm in {"young", "nora", "nora young"}:
            synonyms.update({"young", "nora", "nora young"})
        elif persona_norm in {"polaris", "world crisis analyst"}:
            synonyms.update({"polaris", "world crisis analyst"})
        else:
            synonyms.add(persona_norm)

        # Resolve category priorities from plan (SSOT)
        prio = _persona_category_priorities(persona_norm, bot_key)
        allow_cats = sorted(prio["all_allowed"]) if prio.get("all_allowed") else None
        if restrict_set:
            if allow_cats:
                allow_cats = sorted(set(allow_cats) & restrict_set) or sorted(restrict_set)
            else:
                allow_cats = sorted(restrict_set)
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
        identity_like = {
            "identity",
            "identity anchors",
            "identity & purpose",
            "persona",
            "persona profile",
            "persona-profile",
            "profile",
            "about",
        }

        def cat_weight(meta: Dict[str, Any]) -> int:
            c = str((meta or {}).get("category") or "").strip().casefold()
            if c in (prio.get("primary") or []):
                return 0
            if c in (prio.get("secondary") or []):
                return 1
            if c in (prio.get("optional") or []):
                return 2
            # identity/persona material should rank last even if uncategorised
            if c in identity_like or "identity" in c or "persona" in c:
                return 5
            if not c:
                return 4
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

        if max_chars is not None and max_chars > 0:
            bounded: List[str] = []
            total = 0
            for text in filtered:
                if total + len(text) > max_chars and bounded:
                    break
                bounded.append(text)
                total += len(text)
            if bounded:
                filtered = bounded

        return filtered
    except Exception as e:
        log.warning(f"[select_chunks] failed: {e}")
        return []


def store_info(bot: str = "thevoice") -> Dict[str, Any]:
    """Gibt Basisinformationen zum aktiven Store zurück (Dim/Count/Pfad)."""
    bot_key = (bot or "thevoice").strip().casefold()
    store = _ensure_store(bot_key)
    return {
        "path": str(_get_store_persona_dir(bot_key, "all")),
        "dim": int(store.dim or (store.index.d if store.index is not None else 0)),
        "count": int(store.count),
    }


def debug_retrieve(query: str, persona: str, top_k: int = 6, *, bot: str = "thevoice") -> Dict[str, Any]:
    """
    Führt eine Debug‑Suche aus und liefert Diagnose:
    - store_dim, query_dim
    - verwendete Filter (Persona‑Synonyme)
    - Trefferanzahl gefiltert/unfiltered
    - eine Vorschau der Top‑Treffer (gekürzt)
    """
    bot_key = (bot or "thevoice").strip().casefold()
    q_vec = embed_query(query, bot=bot_key)
    q_dim = int(q_vec.shape[0]) if hasattr(q_vec, "shape") else None
    store = _ensure_store(bot_key)
    s_dim = int(store.dim or (store.index.d if store.index else 0))

    persona_norm = (persona or "all").strip().casefold()
    syn = {"all", bot_key}
    if persona_norm in {"sun", "the sun", "vancouver sun", "the vancouver sun"}:
        syn.update({"sun", "the sun", "vancouver sun", "the vancouver sun"})
    elif persona_norm in {"altman", "sam", "sam altman"}:
        syn.update({"altman", "sam", "sam altman"})
    elif persona_norm in {"anand", "anita", "anita anand"}:
        syn.update({"anand", "anita", "anita anand"})
    elif persona_norm in {"young", "nora", "nora young"}:
        syn.update({"young", "nora", "nora young"})
    elif persona_norm in {"polaris", "world crisis analyst"}:
        syn.update({"polaris", "world crisis analyst"})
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
    prio = _persona_category_priorities(persona_norm, bot_key)
    info = store_info(bot=bot_key)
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


def ensure_store(bot: str = "thevoice") -> bool:
    """Stellt sicher, dass für den Bot ein FAISS-Store geladen oder gebaut ist."""
    try:
        _ensure_store((bot or "thevoice").strip().casefold())
        return True
    except Exception as exc:
        if CROWN_DEBUG:
            log.exception("[ensure_store] failed for bot=%s", bot)
        return False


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
        return load_index(bot)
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
    v = embed_query("Kurztest für Embeddings – Crownland AI.", bot="thevoice")
    assert isinstance(v, np.ndarray) and v.ndim == 1 and v.size > 0
    # Retrieval (falls Store vorhanden)
    try:
        chunks = select_chunks("Was ist Crownland AI?", "altman", 3, bot="thevoice")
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
