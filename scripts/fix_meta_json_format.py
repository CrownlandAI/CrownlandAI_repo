# scripts/fix_meta_json_format.py
import json
import sys
from pathlib import Path
import numpy as np

def main(path: str):
    p = Path(path)
    meta_path = p / "meta.json"
    index_path = p / "faiss.index"

    with open(meta_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        # Try to recover from backup if present and in legacy list form
        backup = p / "meta.json.bak"
        if backup.exists():
            try:
                with open(backup, "r", encoding="utf-8") as bf:
                    bak = json.load(bf)
                if isinstance(bak, list):
                    print("ℹ️ Found legacy backup (list). Converting backup → meta.json …")
                    data = bak
                else:
                    print("✅ meta.json is already an object. No fix needed.")
                    return
            except Exception as e:
                print(f"✅ meta.json is already an object (backup unreadable: {e}). No fix needed.")
                return
        else:
            print("✅ meta.json is already an object. No fix needed.")
            return

    # Legacy forms observed:
    # 1) List[ { text, file, persona, category, format, status, date_valid } ]
    # 2) List[ { text, metadata: { persona, ... } } ]
    # Preserve all known fields by moving everything except 'text' under metadata.
    texts = []
    metadata = []
    for x in data:
        if not isinstance(x, dict):
            continue
        t = x.get("text", "")
        texts.append(t if isinstance(t, str) else str(t))
        if isinstance(x.get("metadata"), dict):
            m = dict(x.get("metadata"))
        else:
            # hoist flat fields into metadata
            m = {k: v for k, v in x.items() if k != "text"}
        # Normalize common persona variants; keep original if present
        if "persona" in m and isinstance(m["persona"], str):
            m["persona"] = m["persona"].strip() or "all"
        metadata.append(m)

    try:
        import faiss  # lazy
        index = faiss.read_index(str(index_path))
        dim = int(index.d)
        count = int(index.ntotal)
    except Exception as e:
        print(f"⚠️ Could not read FAISS index: {e}")
        dim = 3072  # fallback
        count = len(texts)

    fixed = {
        "version": 1,
        "dim": dim,
        "count": count,
        "texts": texts,
        "metadata": metadata,
    }

    backup = p / "meta.json.bak"
    meta_path.rename(backup)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(fixed, f, ensure_ascii=False, indent=2)

    print(f"✅ Converted meta.json to object form. Backup saved as: {backup}")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 fix_meta_json_format.py <vectorstore_path>")
        sys.exit(1)
    main(sys.argv[1])
