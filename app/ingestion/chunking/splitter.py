from typing import List

import logfire

# Jina embeddings reject input over 8194 tokens, so a single chunk must stay small.
MAX_CHUNK_CHARS = 1500


def _split_long(paragraph: str, chunk_size: int) -> List[str]:
    """Cut one oversized paragraph into pieces of at most chunk_size characters."""
    return [paragraph[i : i + chunk_size] for i in range(0, len(paragraph), chunk_size)]


def chunk_text(text: str, chunk_size: int = MAX_CHUNK_CHARS) -> List[str]:
    """
    Simple semantic-ish chunker that splits by paragraphs.
    Ensures no chunk is longer than chunk_size, even when a paragraph has no breaks.
    """
    with logfire.span("Text Chunking", text_length=len(text)):
        if not text.strip():
            return []

        paragraphs = text.split("\n\n")
        chunks = []
        current_chunk = ""

        for p in paragraphs:
            if len(p) > chunk_size:
                # A single paragraph can be very long (dense PDFs). Cut it up.
                if current_chunk.strip():
                    chunks.append(current_chunk.strip())
                    current_chunk = ""
                chunks.extend(_split_long(p, chunk_size))
                continue
            if len(current_chunk) + len(p) < chunk_size:
                current_chunk += p + "\n\n"
            else:
                if current_chunk.strip():
                    chunks.append(current_chunk.strip())
                current_chunk = p + "\n\n"

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        valid_chunks = [c for c in chunks if c.strip()]
        logfire.info(f"Generated {len(valid_chunks)} chunks")
        return valid_chunks
