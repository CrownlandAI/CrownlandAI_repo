# Für systematische Inhalte
# backend/core/chunking/md_chunker.py

import os
import re
import tiktoken


def _load_encoding() -> tiktoken.Encoding:
    """Resolve encoding compatible with the configured OpenAI model."""
    model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
    try:
        return tiktoken.encoding_for_model(model_name)
    except Exception:
        # Fallback covers unknown model identifiers while keeping compatibility.
        return tiktoken.get_encoding("cl100k_base")


ENCODING = _load_encoding()
MAX_TOKENS = int(os.getenv("CHUNK_MAX_TOKENS", "1200"))
OVERLAP = int(os.getenv("CHUNK_OVERLAP_TOKENS", "150"))

def count_tokens(text: str) -> int:
    return len(ENCODING.encode(text))

def _split_large_paragraph(para: str) -> list[str]:
    tokens = ENCODING.encode(para)
    if not tokens:
        return []
    slices = []
    for start in range(0, len(tokens), MAX_TOKENS):
        window = tokens[start:start + MAX_TOKENS]
        chunk = ENCODING.decode(window).strip()
        if chunk:
            slices.append(chunk)
    return slices


def _carry_overlap(prev: list[str]) -> tuple[list[str], int]:
    if OVERLAP <= 0 or not prev:
        return [], 0
    joined = "\n\n".join(prev).strip()
    if not joined:
        return [], 0
    tokens = ENCODING.encode(joined)
    if not tokens:
        return [], 0
    overlap_tokens = tokens[-OVERLAP:]
    overlap_text = ENCODING.decode(overlap_tokens).strip()
    if not overlap_text:
        return [], 0
    return [overlap_text], len(overlap_tokens)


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
            if current:
                chunks.append("\n\n".join(current))
                current, current_tokens = _carry_overlap(current)
            # Token-präzise Aufteilung für übergroße Absätze
            chunks.extend(_split_large_paragraph(para))
            continue

        if current_tokens + tokens > MAX_TOKENS:
            chunks.append("\n\n".join(current))
            current, current_tokens = _carry_overlap(current)

        current.append(para)
        current_tokens += tokens

    if current:
        chunks.append("\n\n".join(current))

    return chunks
