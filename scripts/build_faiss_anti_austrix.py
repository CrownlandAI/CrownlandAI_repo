import sys
import os
import json
from pathlib import Path

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
load_dotenv(dotenv_path="config/.env")

import yaml
from openai import OpenAI
from backend.core.vectorstore.faiss_store import FaissStore

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

INDEX_FILE = "bots/thevoice/prompts/embedding_index.yaml"
VECTOR_PATH = Path("data/vectorstore/thevoice/anti-austrix")
META_PATH = VECTOR_PATH / "meta.json"
EMBEDDING_MODEL = "text-embedding-3-large"

def load_index():
    with open(INDEX_FILE, encoding="utf-8") as f:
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

        file_path = Path("data/embeddings/thevoice") / entry["file"]
        if not file_path.exists():
            print(f"❌ Missing: {file_path}")
            continue

        with open(file_path, encoding="utf-8") as f:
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

    with open(META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta_entries, f, indent=2, ensure_ascii=False)

    print(f"✅ meta.json geschrieben mit {len(meta_entries)} Einträgen.")
    print(f"✅ FAISS index gespeichert unter: {VECTOR_PATH}")

if __name__ == "__main__":
    main()
