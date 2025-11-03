# tests/auto/test_rag_pipeline.py

def test_faiss_load():
    from backend.core.vectorstore.faiss_store import FaissStore
    s = FaissStore("/home/ubuntu/CrownlandAI_new/data/vectorstore/thevoice/all")
    assert s.load()


def test_search_persona_all_or_specific():
    from backend.core.vectorstore.faiss_store import FaissStore
    from numpy import zeros
    s = FaissStore("/home/ubuntu/CrownlandAI_new/data/vectorstore/thevoice/all")
    s.load()
    res = s.search(
        zeros(3072, dtype='float32'),
        top_k=2,
        filters={"persona": ["all", "altman"]},
        use_mmr=True
    )
    assert isinstance(res, list)
    for r in res:
        assert set(["text", "metadata", "score_l2", "index"]).issubset(r.keys())


def test_select_chunks_contract():
    from backend.core import embeddings
    chunks = embeddings.select_chunks("Kurzer Test", "altman", 3)
    assert isinstance(chunks, list)
    assert all(isinstance(c, str) for c in chunks)
