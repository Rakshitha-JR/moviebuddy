"""Phase 2 chunking unit tests."""

import pathlib

from src.ingestion.chunk_titles import (
    DEFAULT_CANONICAL_PATH,
    DEFAULT_CHUNKS_PATH,
    MAX_DOCUMENT_WORDS,
    generate_chunks,
)


def test_phase2_generate_chunks_1_to_1_and_chroma_safe() -> None:
    chunks = generate_chunks(
        canonical_path=DEFAULT_CANONICAL_PATH,
        chunks_path=DEFAULT_CHUNKS_PATH,
    )

    assert len(chunks) == 3000
    ids = [c["id"] for c in chunks]
    assert len(set(ids)) == 3000

    for chunk in chunks:
        doc = chunk["document"]
        assert doc.strip() != ""
        assert len(doc.split()) <= MAX_DOCUMENT_WORDS
        assert "Hook:" in doc
        assert "Overview:" in doc
        assert ": None" not in doc

        # ChromaDB metadata must only contain str, int, float, or bool
        for k, v in chunk["metadata"].items():
            assert isinstance(v, (str, int, float, bool)), f"Invalid type for {k}: {type(v)}"

    assert pathlib.Path(DEFAULT_CHUNKS_PATH).exists()
