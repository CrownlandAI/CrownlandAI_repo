# backend/core/paths.py
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import os
import yaml
from functools import lru_cache

# ------------------------------------------------------------
# .env immer laden (auch bei CLI-Tests, nicht nur via systemd)
# ------------------------------------------------------------
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv(dotenv_path=Path("/home/ubuntu/CrownlandAI_new/config/.env"), override=False)
except Exception:
    pass

# Basisverzeichnis des Projekts
ROOT = Path(os.getenv("CROWN_ROOT", "/home/ubuntu/CrownlandAI_new"))
GOVERNANCE_DIR_DEFAULT = "docs/2025 11 14 CAI NEW governance docs & more"
GOVERNANCE_DOC_DEFAULTS = {
    "architecture_blueprint": f"{GOVERNANCE_DIR_DEFAULT}/crownlandai_architecture_blueprint_2025_1.md",
    "behaviour_protocol": f"{GOVERNANCE_DIR_DEFAULT}/crownlandai_behaviour_protocol_2025_2.md",
    "ethics_calculus": f"{GOVERNANCE_DIR_DEFAULT}/crownlandai_ethics_calculus_2025_1.md",
    "core_charter": f"{GOVERNANCE_DIR_DEFAULT}/crownlandai_core_charter_2025_1.md",
    "integrity_framework": f"{GOVERNANCE_DIR_DEFAULT}/crownlandai_integrity_framework_2025_1.md",
}

_VAR_ROOT_ENV = os.getenv("CROWN_VAR_ROOT")
if _VAR_ROOT_ENV:
    VAR_ROOT = Path(_VAR_ROOT_ENV).expanduser()
else:
    VAR_ROOT = ROOT / "var"
try:
    VAR_ROOT = VAR_ROOT.resolve()
except Exception:
    VAR_ROOT = ROOT / "var"
try:
    VAR_ROOT.mkdir(parents=True, exist_ok=True)
except Exception:
    pass

STATIC_ROOT_DIR = VAR_ROOT / "static_root"
LOGS_ROOT = VAR_ROOT / "logs"
TMP_ROOT = VAR_ROOT / "tmp"
BATCH_RESULTS_ROOT = VAR_ROOT / "batch_results"
DIAGNOSTICS_ROOT = VAR_ROOT / "diagnostics"
SESSIONS_ROOT = VAR_ROOT / "sessions"
DB_ROOT = VAR_ROOT / "db"

# ------------------------------------------------------------
# Zentrale Directories (ENV-Fallbacks)
# ------------------------------------------------------------
# Embeddings Directory (aus ENV oder Default ins Projekt-Data-Verzeichnis)
def _env_embeddings_dir() -> Path:
    raw = os.getenv("EMBEDDINGS_DIR")
    if raw:
        return Path(raw)
    return ROOT / "data" / "vectorstore" / "thevoice"

def list_bot_names() -> list[str]:
    """Return bot identifiers defined in system_map.yaml."""
    bots = _map.get("bots") or {}
    return list(bots.keys())

def get_embeddings_dir(bot: str) -> Path:
    """Resolve vectorstore directory for a given bot (env-aware)."""
    try:
        key, _ = _resolve_bot_config(bot)
    except KeyError:
        key = str(bot).strip().lower()
    env_key = f"EMBEDDINGS_DIR_{key.upper().replace('-', '_')}"
    raw = os.getenv(env_key)
    if raw:
        return Path(raw)

    base = _env_embeddings_dir()
    # If base already targets this bot, keep as-is
    if base.name.lower() == key.lower():
        return base
    # If base points to another bot (e.g. thevoice), place sibling directory next to it
    if base.parent and base.parent.name:
        return base.parent / key
    # Final fallback
    return ROOT / "data" / "vectorstore" / key

def get_embedding_index_path(bot: str) -> Path:
    """Return the SSOT embedding_index for the requested bot."""
    return get_bot_paths(bot).embeddings_index

def get_embedding_plan_path(bot: str) -> Path:
    """Return the embedding_plan path for the requested bot."""
    return get_bot_paths(bot).embedding_plan

# System-Map (SSOT)
SYSTEM_MAP = ROOT / "env/system_map.yaml"


@dataclass(frozen=True)
class BotPaths:
    name: str
    prompts_dir: Path
    systemprompt: Path
    persona_profile: Path
    hashes_file: Path
    voice_map: Path
    embeddings_index: Path
    embedding_plan: Path
    fallbacks_dir: Path | None = None
    preloads_dir: Path | None = None


@dataclass(frozen=True)
class CorePaths:
    governance_dir: Path
    architecture_blueprint: Path
    behaviour_protocol: Path
    ethics_calculus: Path
    core_charter: Path
    integrity_framework: Path

    # Backwards-compatible aliases
    @property
    def cab_dir(self) -> Path:
        return self.governance_dir

    @property
    def cab_doc(self) -> Path:
        return self.architecture_blueprint

    @property
    def behaviour_rules(self) -> Path:
        return self.behaviour_protocol

    @property
    def ethics_core(self) -> Path:
        return self.ethics_calculus


def _p(rel: str) -> Path:
    return ROOT / rel


def _resolve_core_path(value: str | None, canonical: str, legacy: str | None = None) -> Path:
    """
    Resolve governance artefact paths while preserving backward compatibility.

    Prefer the configured value if it exists, otherwise fall back to the canonical
    2025-11-14 governance drop; as a last resort, use an optional legacy path.
    """

    candidates: list[str] = []
    if value:
        candidates.append(value)
    candidates.append(canonical)
    if legacy:
        candidates.append(legacy)

    for candidate in candidates:
        path = _p(candidate)
        try:
            if path.exists():
                return path
        except Exception:
            continue
    # None of the candidates exist; favour the canonical path so callers get a deterministic value.
    return _p(canonical)


def _safe_load_map(path: Path) -> dict:
    if not path.is_file():
        return {
            "bots": {
                "thevoice": {
                    "prompts_dir": "bots/thevoice/prompts",
                    "systemprompt": "bots/thevoice/prompts/thevoice_1.0_systemprompt.md",
                    "persona_profile": "bots/thevoice/prompts/thevoice_1.0_persona-profile.yaml",
                    "hashes_file": "bots/thevoice/prompts/hashes.yaml",
                    "voice_map": "bots/thevoice/prompts/voice_map.yaml",
                    "embeddings_index": "bots/thevoice/prompts/embedding_index.yaml",
                    "embedding_plan": "bots/thevoice/prompts/thevoice_2.0_embedding_plan.yaml",
                }
            },
            "core": {
                "governance_dir": GOVERNANCE_DIR_DEFAULT,
                "architecture_blueprint": GOVERNANCE_DOC_DEFAULTS["architecture_blueprint"],
                "behaviour_protocol": GOVERNANCE_DOC_DEFAULTS["behaviour_protocol"],
                "ethics_calculus": GOVERNANCE_DOC_DEFAULTS["ethics_calculus"],
                "core_charter": GOVERNANCE_DOC_DEFAULTS["core_charter"],
                "integrity_framework": GOVERNANCE_DOC_DEFAULTS["integrity_framework"],
                "asr_backend": os.getenv("ASR_BACKEND", "prod"),
            },
        }
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


_map = _safe_load_map(SYSTEM_MAP)


def _resolve_bot_config(name: str) -> tuple[str, dict]:
    if not name:
        raise KeyError("Bot name must be provided")
    want = str(name).strip()
    bots = _map.get("bots", {}) or {}
    if want in bots:
        return want, bots[want]
    for key, value in bots.items():
        if key.lower() == want.lower():
            return key, value
    raise KeyError(f"Bot {name!r} is not defined in system_map.yaml")


def _build_bot_paths(name: str) -> BotPaths:
    key, b = _resolve_bot_config(name)
    # Resolve candidate paths
    prompts_dir = _p(b["prompts_dir"])
    systemprompt = _p(b["systemprompt"])
    persona_profile = _p(b["persona_profile"])
    hashes_file = _p(b["hashes_file"])
    voice_map = _p(b["voice_map"])
    embeddings_index = _p(b["embeddings_index"])
    embedding_plan = _p(b["embedding_plan"])
    # Compatibility: if embedding_plan points to legacy name but 2.0 file exists, prefer 2.0
    try:
        if (not embedding_plan.is_file()) and (prompts_dir / "thevoice_2.0_embedding_plan.yaml").is_file():
            embedding_plan = prompts_dir / "thevoice_2.0_embedding_plan.yaml"
    except Exception:
        pass
    return BotPaths(
        name=key,
        prompts_dir=prompts_dir,
        systemprompt=systemprompt,
        persona_profile=persona_profile,
        hashes_file=hashes_file,
        voice_map=voice_map,
        embeddings_index=embeddings_index,
        embedding_plan=embedding_plan,
        fallbacks_dir=_p(b.get("fallbacks_dir", "data/fallbacks")),
        preloads_dir=_p(b.get("preloads_dir", f"data/preloads/{name}")),
    )


@lru_cache(maxsize=None)
def get_bot_paths(name: str) -> BotPaths:
    """Cached accessor that normalises bot names before resolving."""
    return _build_bot_paths(name)


def load_core_paths() -> CorePaths:
    c = _map.get("core", {})
    return CorePaths(
        governance_dir=_resolve_core_path(
            c.get("governance_dir") or c.get("cab_dir"),
            GOVERNANCE_DIR_DEFAULT,
            "docs/governance",
        ),
        architecture_blueprint=_resolve_core_path(
            c.get("architecture_blueprint") or c.get("cab_doc"),
            GOVERNANCE_DOC_DEFAULTS["architecture_blueprint"],
            "docs/governance/CAB_1.2_EN.txt",
        ),
        behaviour_protocol=_resolve_core_path(
            c.get("behaviour_protocol") or c.get("behaviour_rules"),
            GOVERNANCE_DOC_DEFAULTS["behaviour_protocol"],
            "docs/governance/Crownbot-Behaviour_1.2_EN.txt",
        ),
        ethics_calculus=_resolve_core_path(
            c.get("ethics_calculus") or c.get("ethics_core"),
            GOVERNANCE_DOC_DEFAULTS["ethics_calculus"],
            "docs/governance/crownland-ethics-core_EN.txt",
        ),
        core_charter=_resolve_core_path(
            c.get("core_charter"),
            GOVERNANCE_DOC_DEFAULTS["core_charter"],
        ),
        integrity_framework=_resolve_core_path(
            c.get("integrity_framework"),
            GOVERNANCE_DOC_DEFAULTS["integrity_framework"],
        ),
    )


THEVOICE = get_bot_paths("thevoice")
EMBEDDINGS_DIR = get_embeddings_dir("thevoice")
CORE = load_core_paths()

# Abgeleitete zentrale Pfade (bestehende Konstanten beibehalten)
EMBEDDING_INDEX = get_embedding_index_path("thevoice")
EMBEDDING_PLAN = get_embedding_plan_path("thevoice")

# Backwards compatibility – für Altcode, der CORE_DIR importiert
CORE_DIR = CORE.governance_dir  # Nur Alias, bitte nicht mehr verwenden

# ASR-Backend-Flags
ASR_BACKEND = str(_map.get("core", {}).get("asr_backend") or os.getenv("ASR_BACKEND", "prod") or "prod")
