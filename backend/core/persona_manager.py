import os
from pathlib import Path
from typing import Tuple, List, Final, Dict
import yaml

# Neue Pfadquelle: SSOT über system_map (siehe backend.core.paths)
# BOT_EMB entfällt in der neuen Architektur.
from backend.core.paths import ROOT, EMBEDDING_INDEX, get_bot_paths, list_bot_names

# -----------------------------------------------------------------------------
# Neue API (ohne Bot-Argument), SSOT-konform
# -----------------------------------------------------------------------------

def load_index() -> dict:
    """
    Lädt den Embedding-Index aus EMBEDDING_INDEX (SSOT) und gibt ihn als Dict zurück.
    Wirft FileNotFoundError / ValueError bei Invalidität.
    """
    idx_path: Path = EMBEDDING_INDEX
    base_dir: Path = idx_path.parent

    if not idx_path.is_file() or idx_path.stat().st_size == 0:
        raise FileNotFoundError(f"Embedding index fehlt oder ist leer: {idx_path}")

    # Mindestens eine .zip im gleichen Verzeichnis wie der Index (wie bisherige Logik)
    zips = [p for p in os.listdir(base_dir) if str(p).lower().endswith(".zip")]
    if len(zips) == 0:
        raise ValueError(f"Keine Embedding-ZIPs gefunden in {base_dir}")

    with open(idx_path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def select_chunks(query: str, persona: str, top_k: int = 6) -> List[str]:
    """
    Selektiert die besten Chunks anhand von Query/Persona.
    Schritt 5a: Vektor-Suche / Scoring muss hier implementiert werden.
    """
    # TODO: Scoring/Vector Matching folgt in Schritt 5a
    return []


def get_context(chunks: List[str]) -> str:
    """
    Baut aus Chunks einen zusammenhängenden Kontextstring.
    """
    return "\n".join(chunks)


# -----------------------------------------------------------------------------
# Legacy-Kompatibilität (alte Signaturen mit Bot-Argument)
# -----------------------------------------------------------------------------

def _legacy_base_for_bot(bot: str) -> Path:
    """
    Nur für Altkompatibilität: rekonstruiert den bisherigen Embeddings-Pfad pro Bot.
    Hinweis: In der neuen SSOT-Variante wird EMBEDDING_INDEX verwendet.
    """
    return ROOT / "data" / "embeddings" / bot


def load_index_legacy(bot: str) -> Tuple[bool, str, str]:
    """
    Altkompatible Variante der alten load_index(bot)-Signatur.
    Behält das alte Rückgabeformat (bound, idx, base) bei.
    """
    base = _legacy_base_for_bot(bot)
    idx = base / "embedding_index.yaml"
    zips = [f for f in os.listdir(base) if f.lower().endswith(".zip")] if base.is_dir() else []
    bound = idx.is_file() and idx.stat().st_size > 0 and len(zips) > 0
    return bound, str(idx), str(base)


def read_index(bot: str):
    """
    Altkompatibler Wrapper: versucht neue SSOT-Ladung,
    fällt bei Fehlern auf das alte Schema zurück.
    """
    # Neuer Weg (bevorzugt)
    try:
        return load_index()
    except Exception:
        # Fallback auf alte Semantik
        ok, idx, _ = load_index_legacy(bot)
        if not ok:
            return None
        with open(idx, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)


# --- Public API: stable accessors for the active persona ----------------------

try:
    _ACTIVE_PERSONA_NAME  # existiert schon?
except NameError:
    _ACTIVE_PERSONA_NAME = "sun"  # testbarer Default ohne UI/Session


def set_active_persona(name: str) -> None:
    """
    Einheitlicher Setter, wird vom /persona-Endpoint aufgerufen.
    """
    global _ACTIVE_PERSONA_NAME
    _ACTIVE_PERSONA_NAME = str(name).strip().lower()


def get_active_persona() -> str:
    """
    Einheitlicher Getter für alle Consumer (WS, Embeddings, Response).
    """
    return _ACTIVE_PERSONA_NAME


# Backwards-compat alias, falls irgendwo get_active() erwartet wird:
def get_active() -> str:
    return get_active_persona()


# --- Public, session-aware Persona API ---------------------------------------
from dataclasses import dataclass
from typing import Literal, Optional
import pathlib, yaml
from backend.core import state  # kleiner In-Memory-Session-Store

PersonaMode = Literal["voice", "text", "text_only"]

@dataclass(frozen=True)
class PersonaInfo:
    name: str
    voice_id: Optional[str]
    io_mode: PersonaMode  # "voice" | "text"

# IO-Mode-Mapping (Sun = Text-only, Rest = Voice)
PERSONA_IO_MODE = {
    "sun": "text",
    "altman": "voice",
    "anand": "voice",
    "young": "voice",
    "polaris": "voice",
}

# Voice-IDs (SSOT) – YAML-basierter Resolver (strikte SSOT)
from pathlib import Path
from typing import Optional
import yaml

VOICE_MAP_CACHE: Dict[str, dict] = {}

_CANON = {
    "sam altman": "altman",
    "altman": "altman",
    "sam": "altman",
    "anita anand": "anand",
    "anand": "anand",
    "nora young": "young",
    "young": "young",
    "nora": "young",
    "the vancouver sun": "sun",
    "vancouver sun": "sun",
    "sun": "sun",
    "polaris": "polaris",
    "world crisis analyst": "polaris",
}


def _load_voice_map(bot: str) -> dict:
    key = str(bot).strip().lower()
    if key in VOICE_MAP_CACHE:
        return VOICE_MAP_CACHE[key]
    try:
        path = get_bot_paths(bot).voice_map
    except Exception:
        VOICE_MAP_CACHE[key] = {}
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    VOICE_MAP_CACHE[key] = data
    return data

def _canon(key: str) -> str:
    k = (key or "").strip().lower()
    return _CANON.get(k, k)

def resolve_voice_id(persona: str, *, bot: str | None = None) -> Optional[str]:
    """
    Liefert die Voice-ID aus voice_map.yaml.
    Unterstützt zwei gängige Strukturen:
    1) {"personas": {"altman": {"voice_id": "..."}, ...}}
    2) {"altman": {"voice_id": "..."} } oder {"altman": "..."}
    """
    p = _canon(persona)
    if p == "sun":  # Text-Only
        return None
    candidates: List[str] = []
    if bot:
        candidates.append(str(bot).strip().lower())
    else:
        # Prioritise The Voice for legacy personas, then include all configured bots
        candidates.append("thevoice")
        for name in list_bot_names():
            key = str(name).strip().lower()
            if key not in candidates:
                candidates.append(key)
    for candidate in candidates:
        spec = _load_voice_map(candidate) or {}
        node = None
        if isinstance(spec.get("personas"), dict):
            node = spec["personas"].get(p)
        else:
            node = spec.get(p)
        if isinstance(node, dict):
            vid = node.get("voice_id") or node.get("id") or node.get("voiceId")
            if vid:
                return str(vid)
        elif isinstance(node, str):
            val = node.strip()
            if val:
                return val
    return None

def set_active_persona(session_id: str, persona: str) -> PersonaInfo:
    """Vom /persona-Endpoint aufrufen: setzt Persona je Session und gibt Info zurück."""
    p = str(persona).strip().lower()
    base_mode = PERSONA_IO_MODE.get(p, "voice")
    overrides = state.session_override_get(session_id)
    if overrides.get("text_only"):
        mode = "text" if p == "sun" else "text_only"
        vid = None
    else:
        mode = base_mode
        vid = resolve_voice_id(p)
    info = PersonaInfo(name=p, voice_id=vid, io_mode=mode)
    state.sessions_set(session_id, info)
    return info

def get_active_persona(session_id: str, default: str = "sun") -> PersonaInfo:
    """Liefert PersonaInfo für die Session; fallback 'sun' (testbar ohne UI)."""
    info = state.sessions_get(session_id)
    if info is None:
        persona_name = default
        voice_id = resolve_voice_id(default)
        mode = PERSONA_IO_MODE.get(default, "voice")
    else:
        persona_name = getattr(info, "name", default)
        voice_id = getattr(info, "voice_id", None)
        mode = getattr(info, "io_mode", PERSONA_IO_MODE.get(persona_name, "voice"))

    overrides = state.session_override_get(session_id)
    if overrides.get("text_only"):
        mode = "text" if persona_name == "sun" else "text_only"
        voice_id = None
    elif not voice_id and mode != "text":
        voice_id = resolve_voice_id(persona_name)

    normalized = PersonaInfo(persona_name, voice_id, mode)
    state.sessions_set(session_id, normalized)
    return normalized

# Backwards-Compat (nur falls Altcode noch get_active() nutzt)
def get_active() -> str:
    return get_active_persona("__process__").name

# --- PersonaManager Singleton (SSOT-konform) ------------------------

class PersonaManager:
    """Session-gebundener Persona-State-Controller (Singleton)."""

    def activate(self, session_id: str, persona: str, lang: str = "en", voice_id: Optional[str] = None) -> PersonaInfo:
        # Nutzt die bestehende API
        return set_active_persona(session_id, persona)

    def current(self, session_id: str) -> PersonaInfo:
        return get_active_persona(session_id)

# Globale Instanz für Importe
persona_manager = PersonaManager()
