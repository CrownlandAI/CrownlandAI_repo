from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
VOICE_STORE = ROOT / "data" / "vectorstore" / "thevoice" / "all"


@pytest.fixture(scope="module")
def voice_faiss_path() -> Path:
    """
    Provide a normalized FAISS path or skip if the vectorstore is absent.
    """

    if not VOICE_STORE.exists():
        pytest.skip(f"Vectorstore missing at {VOICE_STORE}")
    return VOICE_STORE


def test_faiss_load(voice_faiss_path: Path):
    from backend.core.vectorstore.faiss_store import FaissStore

    store = FaissStore(voice_faiss_path)
    assert store.load()


def test_search_persona_all_or_specific(voice_faiss_path: Path):
    from backend.core.vectorstore.faiss_store import FaissStore

    store = FaissStore(voice_faiss_path)
    store.load()
    res = store.search(
        np.zeros(3072, dtype="float32"),
        top_k=2,
        filters={"persona": ["all", "altman"]},
        use_mmr=True,
    )
    assert isinstance(res, list)
    for r in res:
        assert {"text", "metadata", "score_l2", "index"}.issubset(r.keys())


def test_select_chunks_contract():
    from backend.core import embeddings

    chunks = embeddings.select_chunks("Kurzer Test", "altman", 3)
    assert isinstance(chunks, list)
    assert all(isinstance(c, str) for c in chunks)
