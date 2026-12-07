"""Phase 3 vector store tests."""

import pathlib

from src.app.retriever import MovieBuddyRetriever
from src.ingestion.build_vector_store import (
    DEFAULT_CHUNKS_PATH,
    build_vector_store,
    search_family_thriller,
    verify_vector_store,
)


def test_phase3_build_and_query_family_thriller(tmp_path: pathlib.Path) -> None:
    chroma_dir = tmp_path / "chroma"
    count = build_vector_store(
        chunks_path=DEFAULT_CHUNKS_PATH,
        chroma_dir=chroma_dir,
    )
    assert count == 3000
    assert verify_vector_store(chroma_dir=chroma_dir) == count

    results = search_family_thriller(
        query="suspenseful family thriller",
        chroma_dir=chroma_dir,
        top_k=5,
    )
    assert 1 <= len(results) <= 5
    for item in results:
        assert item["title_id"]
        assert item["title"]

    retriever = MovieBuddyRetriever(chroma_dir=chroma_dir)
    result = retriever.retrieve("Suspenseful thriller movie")
    assert result.total_filtered_count > 500
    assert len(result.candidates) == 5
    for candidate in result.candidates:
        assert candidate["type"] == "Movie"
        assert 0 < result.similarity_scores[candidate["title_id"]] <= 1
