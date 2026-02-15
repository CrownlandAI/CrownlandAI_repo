# =============================================================================
# NeuroTrust Backend Module
# File: rag.py
# Version: 2.0
# Date: 2026-02-13
# Change Scope:
# - Added PSD Task Taxonomy embedding category
# - Added Task_State and Integrity_Flag embedding hooks
# - Adjusted category inference for taxonomy anchoring
# =============================================================================
# rag.py
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from backend.core import embeddings

# NeuroTrust-specific retrieval tuning: prefer legal/flow/PSD material, cap context size,
# and skip RAG for obvious small-talk inputs.
DEFAULT_MAX_CONTEXT_CHARS = 2200
DEFAULT_TOP_K = 5

# Include taxonomy support as a base category so tasks stay anchored.
_BASE_CATEGORIES = (
    "legal_frameworks",
    "psd_framework",
    "compliance",
    "assessment_flow",
    "psd_task_taxonomy",          # NEW (Taxonomy Universe)
    "task_state_model",           # NEW (Observed/Emerging/Developmental)
    "integrity_flag_model",       # NEW (Integrity flags)
)

_LEGAL_TERMS = (
    "ada",
    "acaa",
    "eaa",
    "faa",
    "tsa",
    "flight",
    "airline",
    "airport",
    "housing",
    "landlord",
    "lease",
    "work",
    "job",
    "employer",
    "hr",
    "office",
    "accommodation",
    "documentation",
    "policy",
    "compliance",
    "regulation",
    "law",
    "rights",
    "travel",
)

_CLINICAL_TERMS = (
    "panic",
    "anxiety",
    "trigger",
    "flashback",
    "coping",
    "distress",
    "ptsd",
    "adhd",
    "nightmare",
    "sleep",
    "symptom",
    "fear",
    "dissociation",
    "dissociat",
)

_REPORT_TERMS = (
    "report",
    "letter",
    "template",
    "form",
    "write",
    "document",
    "summary",
    "assessment",
    "evaluation",
    "evidence",
    "note",
)

_GUIDE_TERMS = (
    "script",
    "conversation",
    "voice",
    "say",
    "respond",
    "phrasing",
    "prompt",
)

_TASK_TERMS = (
    "task",
    "tasks",
    "personal task",
    "task map",
    "taxonomy",
    "category",
    "category_code",
    "task_state",
    "observed",
    "emerging",
    "developmental",
    "int",
    "alt",
    "dps",
    "cog",
    "soc",
    "ngt",
    "saf",
    "med-x",
    "mob-x",
    "pres",
)


def _normalize(text: str) -> str:
    return " ".join((text or "").strip().split()).lower()


def _contains_any(text: str, terms: Sequence[str]) -> bool:
    return any(term in text for term in terms)


def should_use_neurotrust_rag(text: str, turn_index: Optional[int] = None) -> bool:
    """
    Gate RAG usage for NeuroTrust:
    - Skip chit-chat/very short inputs unless they contain critical domain terms.
    - Allow RAG on key legal/clinical/task keywords even when the input is brief.
    """
    clean = (text or "").strip()
    if not clean:
        return False
    low = _normalize(clean)

    critical_terms = (
        "panic",
        "ptsd",
        "adhd",
        "anxiety",
        "dissociation",
        "ada",
        "acaa",
        "eaa",
        "tsa",
        "airport",
        "flight",
        "housing",
        "accommodation",
        "work",
        "job",
        "task",
        "tasks",
        "taxonomy",
    )
    if any(term in low for term in critical_terms):
        return True

    if not embeddings.should_use_rag(clean):
        return False

    if turn_index is not None and turn_index <= 1 and len(low.split()) <= 3:
        return False
    return True


def infer_neurotrust_categories(text: str) -> List[str]:
    """Map user intent to embedding categories with legal/compliance + taxonomy bias."""
    low = _normalize(text)
    categories: List[str] = list(_BASE_CATEGORIES)

    if _contains_any(low, _LEGAL_TERMS):
        categories.extend(["legal_frameworks", "psd_framework", "compliance"])

    if _contains_any(low, _CLINICAL_TERMS):
        categories.extend(["clinical_core", "assessment_flow", "assessment"])

    if _contains_any(low, _REPORT_TERMS):
        categories.extend(["assessment_templates", "assessment", "compliance"])

    if _contains_any(low, _GUIDE_TERMS):
        categories.extend(["voice_mode", "conversational_guides"])

    if _contains_any(low, _TASK_TERMS):
        categories.extend(["psd_task_taxonomy", "task_state_model", "integrity_flag_model"])

    if "ethic" in low or "bias" in low or "integrity" in low:
        categories.append("ethics")

    # stable de-dup + order preservation
    seen = set()
    ordered: List[str] = []
    for cat in categories:
        c = cat.strip().casefold()
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)
    return ordered


def build_neurotrust_grounding(
    text: str,
    *,
    turn_index: Optional[int],
    bot: str,
    persona: str,
    max_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
    top_k: int = DEFAULT_TOP_K,
) -> Tuple[Optional[List[str]], dict]:
    """
    Decide whether to retrieve embeddings for this turn and return a trimmed context payload.
    Returns (grounding, meta) where grounding is a list of context strings or None.
    """
    meta = {"use_rag": False, "categories": [], "chunks": 0, "chars": 0}
    if not should_use_neurotrust_rag(text, turn_index=turn_index):
        return None, meta

    categories = infer_neurotrust_categories(text)
    meta["use_rag"] = True
    meta["categories"] = categories

    chunks = embeddings.select_chunks(
        text,
        persona,
        top_k=top_k,
        bot=bot,
        restrict_categories=categories,
        max_chars=max_chars,
    )
    if not chunks:
        return None, meta

    context = embeddings.get_context(chunks, max_chars=max_chars)
    if not context:
        return None, meta

    meta["chunks"] = len(chunks)
    meta["chars"] = len(context)
    return [context], meta
