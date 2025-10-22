import sys
import os
import json
from pathlib import Path

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
load_dotenv(dotenv_path="config/.env")

import yaml
import tiktoken
from openai import OpenAI
from backend.core.chunking.md_chunker import chunk_markdown
from backend.core.vectorstore.faiss_store import FaissStore

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

INDEX_FILE = "bots/thevoice/prompts/embedding_index.yaml"
EMBEDDING_MODEL = "text-embedding-3-large"
VECTOR_PATH = Path("data/vectorstore/thevoice")
LEGACY_ITEMS_PATH = VECTOR_PATH / "all" / "items.json"


def _resolve_encoding() -> tiktoken.Encoding:
    model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
    try:
        return tiktoken.encoding_for_model(model_name)
    except Exception:
        return tiktoken.get_encoding("cl100k_base")


TOKEN_ENCODING = _resolve_encoding()

def load_index():
    with open(INDEX_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f)["embeddings"]

def get_embedding(text: str) -> list[float]:
    resp = client.embeddings.create(model=EMBEDDING_MODEL, input=text)
    return resp.data[0].embedding

def truncate(text, max_tokens=800):
    tokens = TOKEN_ENCODING.encode(text)
    if len(tokens) <= max_tokens:
        return text
    return TOKEN_ENCODING.decode(tokens[:max_tokens])

def normalize_persona(raw_val: str | None) -> str:
    if not raw_val:
        return "all"
    val = str(raw_val).strip().lower()
    return "all" if val in ("unknown", "null", "") else val

def main():
    entries = load_index()
    meta_entries = []
    all_vectors = []

    for entry in entries:
        if entry["category"] == "anti-austrix":
            continue  # handled in separate script

        file_path = Path("data/embeddings/thevoice") / entry["file"]
        if not file_path.exists():
            print(f"❌ Missing: {file_path}")
            continue

        with open(file_path, encoding="utf-8") as f:
            text = f.read()

        chunks = chunk_markdown(text)
        print(f"📄 {entry['file']} → {len(chunks)} chunks")

        for chunk in chunks:
            truncated = truncate(chunk)
            embedding = get_embedding(truncated)

            persona = normalize_persona(entry.get("persona"))

            # Vektor für Faiss
            all_vectors.append({
                "text": truncated,
                "embedding": embedding,
                "metadata": entry
            })

            # Metadaten für meta.json
            meta_entries.append({
                "text": truncated,
                "file": entry.get("file"),
                "persona": persona,
                "category": entry.get("category"),
                "format": entry.get("format"),
                "status": entry.get("status"),
                "date_valid": entry.get("date_valid")
            })

    # Speichere FAISS Index (in /all)
    out_path = VECTOR_PATH / "all"
    out_path.mkdir(parents=True, exist_ok=True)
    index = FaissStore(path=out_path)
    index.add(all_vectors)
    index.save()

    # Zusätzlich: schreibe ein lesbares Items-Listing (verwechsle nicht mit FaissStore meta.json)
    with open(LEGACY_ITEMS_PATH, "w", encoding="utf-8") as f:
        json.dump(meta_entries, f, indent=2, ensure_ascii=False)

    print(f"✅ items.json geschrieben mit {len(meta_entries)} Einträgen.")
    print(f"✅ FAISS index gespeichert unter: {out_path} (meta.json via FaissStore) ")

if __name__ == "__main__":
    main()
