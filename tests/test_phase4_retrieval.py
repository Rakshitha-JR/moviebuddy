"""Phase 4 retrieval, strict filtering, zero-match, and similar-title tests."""

import pytest

from src.app.retriever import (
    DEFAULT_CANONICAL_PATH,
    MovieBuddyRetriever,
    QueryFilters,
    parse_query,
)
from src.vector_store import VectorIndexUnavailableError


def _token_overlap_similarity(query_text: str, candidate_ids: list[str], canonical: dict) -> dict[str, float]:
    """Deterministic lightweight similarity scorer for unit tests without native DLLs."""
    q_tokens = set(query_text.lower().split())
    scores: dict[str, float] = {}
    for tid in candidate_ids:
        rec = canonical[tid]
        doc = " ".join(
            [
                rec.get("title", ""),
                " ".join(rec.get("mood") or []),
                " ".join(rec.get("themes") or []),
                " ".join(rec.get("genres") or []),
                rec.get("hook", ""),
                rec.get("overview", ""),
            ]
        ).lower()
        d_tokens = set(doc.split())
        scores[tid] = len(q_tokens & d_tokens) / max(1, len(q_tokens))
    return scores


def _make_retriever() -> MovieBuddyRetriever:
    r = MovieBuddyRetriever(canonical_path=DEFAULT_CANONICAL_PATH)
    r._similarity_fn = lambda q, ids: _token_overlap_similarity(q, ids, r.canonical)
    return r


def test_parse_query_extracts_multi_filters_and_aliases() -> None:
    qf = parse_query(
        "Something light about friendship, Kannada or Hindi, under two hours, free to watch on Hotstar with family, no violence"
    )
    assert set(qf.languages) == {"Kannada", "Hindi"}
    assert qf.intensity == "Light"
    assert qf.max_runtime_min == 120
    assert qf.free_to_watch is True
    assert qf.platforms == ["JioHotstar"]
    assert "Family" in qf.watch_with
    assert "Violence" in qf.avoid_content_notes


def test_strict_metadata_filtering_and_max_five_cap() -> None:
    retriever = _make_retriever()
    res = retriever.retrieve(
        "Something light about friendship, Kannada or Hindi, under two hours, free to watch"
    )
    assert 1 <= len(res.candidates) <= 5
    for rec in res.candidates:
        assert rec["language"] in ("Kannada", "Hindi")
        assert rec["intensity"] == "Light"
        assert rec["runtime_min"] is not None and rec["runtime_min"] <= 120
        assert rec["free_to_watch"] is True


def test_content_notes_exclusion_and_watch_with() -> None:
    retriever = _make_retriever()
    res = retriever.retrieve("Suggest a movie to watch with family, no violence, no gore")
    assert 1 <= len(res.candidates) <= 5
    for rec in res.candidates:
        assert "Family" in rec["watch_with"] or "Anyone" in rec["watch_with"]
        assert not set(rec["content_notes"]).intersection({"Violence", "Gore"})


def test_zero_match_never_silently_relaxes_and_suggests_relaxations() -> None:
    retriever = _make_retriever()
    impossible = QueryFilters(
        semantic_query="French series free on aha under 10 min",
        languages=["French"],
        title_type="Series",
        platforms=["aha"],
        free_to_watch=True,
        max_runtime_min=10,
    )
    res = retriever.retrieve("impossible query", filters_override=impossible)
    assert res.candidates == []
    assert res.total_filtered_count == 0
    assert len(res.relaxation_suggestions) >= 1


def test_similar_title_excludes_seed_and_handles_missing_seed() -> None:
    retriever = _make_retriever()
    res = retriever.retrieve("Suggest something similar to Interstellar")
    assert res.seed_title_matched == "Interstellar"
    assert 1 <= len(res.candidates) <= 5
    assert all(rec["title"] != "Interstellar" for rec in res.candidates)

    missing = retriever.retrieve("Suggest something similar to NonExistentMovieXYZ123")
    assert missing.candidates == []
    assert missing.seed_title_missing == "NonExistentMovieXYZ123"


def test_missing_index_is_reported_without_creating_a_database(tmp_path) -> None:
    chroma_dir = tmp_path / "missing"
    retriever = MovieBuddyRetriever(chroma_dir=chroma_dir)

    with pytest.raises(VectorIndexUnavailableError, match="Phase 3 index is missing"):
        retriever.retrieve("Suspenseful thriller movie")

    assert not chroma_dir.exists()
