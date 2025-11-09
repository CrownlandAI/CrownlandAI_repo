import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT_DIR))

load_dotenv(ROOT_DIR / "config/.env")

import yaml
from openai import OpenAI

from backend.core.env import get_env
from backend.core.vectorstore.faiss_store import FaissStore

API_KEY = get_env("OPENAI_API_KEY")
if not API_KEY:
    raise RuntimeError("OPENAI_API_KEY is not configured (env variable or *_FILE secret)")

client = OpenAI(api_key=API_KEY)

INDEX_FILE = ROOT_DIR / "bots/thevoice/prompts/embedding_index.yaml"
VECTOR_PATH = ROOT_DIR / "data/vectorstore/thevoice/anti-austrix"
META_PATH = VECTOR_PATH / "meta.json"
EMBEDDING_MODEL = "text-embedding-3-large"

def load_index():
    with INDEX_FILE.open(encoding="utf-8") as f:
        return yaml.safe_load(f)["embeddings"]

def get_embedding(text: str) -> list[float]:
    resp = client.embeddings.create(model=EMBEDDING_MODEL, input=text)
    return resp.data[0].embedding

def parse_scenarios(text: str) -> list[dict]:
    chunks = []
    buffer = []
    meta = {}
    for line in text.splitlines():
        if line.strip().startswith("intent_class:"):
            if buffer:
                chunks.append({"text": "\n".join(buffer), "metadata": meta})
                buffer = []
            meta = {"intent_class": line.split(":", 1)[1].strip()}
        elif ":" in line and len(buffer) == 0:
            key, val = line.split(":", 1)
            meta[key.strip()] = val.strip()
        else:
            buffer.append(line)
    if buffer:
        chunks.append({"text": "\n".join(buffer), "metadata": meta})
    return chunks

def main():
    VECTOR_PATH.mkdir(parents=True, exist_ok=True)
    entries = load_index()
    all_vectors = []
    meta_entries = []

    for entry in entries:
        if entry["category"] != "anti-austrix":
            continue

        file_path = ROOT_DIR / "data/embeddings/thevoice" / entry["file"]
        if not file_path.exists():
            print(f"❌ Missing: {file_path}")
            continue

        with file_path.open(encoding="utf-8") as f:
            text = f.read()

        scenarios = parse_scenarios(text)
        print(f"🛡️  {entry['file']} → {len(scenarios)} Szenarien")

        for sc in scenarios:
            embedding = get_embedding(sc["text"])
            merged_meta = {**entry, **sc["metadata"]}

            # Vektor für FAISS
            all_vectors.append({
                "text": sc["text"],
                "embedding": embedding,
                "metadata": merged_meta
            })

            # Metadaten für meta.json
            meta_entries.append({
                "text": sc["text"],
                "file": entry.get("file"),
                "intent_class": sc["metadata"].get("intent_class"),
                "persona": merged_meta.get("persona", "all"),
                "category": merged_meta.get("category"),
                "format": merged_meta.get("format"),
                "status": merged_meta.get("status"),
                "date_valid": merged_meta.get("date_valid")
            })

    # Speichern
    index = FaissStore(path=VECTOR_PATH)
    index.add(all_vectors)
    index.save()

    with META_PATH.open("w", encoding="utf-8") as f:
        json.dump(meta_entries, f, indent=2, ensure_ascii=False)

    print(f"✅ meta.json geschrieben mit {len(meta_entries)} Einträgen.")
    print(f"✅ FAISS index gespeichert unter: {VECTOR_PATH}")

if __name__ == "__main__":
    main()
