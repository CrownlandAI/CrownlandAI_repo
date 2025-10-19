# Für systematische Inhalte
# backend/core/chunking/md_chunker.py

import os
import re
import tiktoken

ENCODING = tiktoken.encoding_for_model("gpt-4")
MAX_TOKENS = int(os.getenv("CHUNK_MAX_TOKENS", "650"))
OVERLAP = int(os.getenv("CHUNK_OVERLAP_TOKENS", "80"))

def count_tokens(text: str) -> int:
    return len(ENCODING.encode(text))

def chunk_markdown(text: str) -> list[str]:
    # Grobe Aufteilung nach Absätzen
    paragraphs = re.split(r'\n{2,}', text)
    chunks = []
    current = []
    current_tokens = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        tokens = count_tokens(para)

        if tokens > MAX_TOKENS:
            # Brute-force fallback für zu große Absätze
            words = para.split()
            while words:
                slice = words[:MAX_TOKENS]
                chunks.append(" ".join(slice))
                words = words[MAX_TOKENS:]
            continue

        if current_tokens + tokens > MAX_TOKENS:
            chunks.append("\n\n".join(current))
            # Overlap aufbauen
            if OVERLAP > 0 and current:
                overlap_text = current[-1]
                current = [overlap_text]
                current_tokens = count_tokens(overlap_text)
            else:
                current = []
                current_tokens = 0

        current.append(para)
        current_tokens += tokens

    if current:
        chunks.append("\n\n".join(current))

    return chunks
