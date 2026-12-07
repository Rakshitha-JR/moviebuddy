"""Phase 2: Convert cleaned canonical title records into 1:1 semantic chunks."""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from dotenv import load_dotenv

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_CANONICAL_PATH = ROOT_DIR / "data" / "processed" / "titles_canonical.json"
DEFAULT_CHUNKS_PATH = ROOT_DIR / "data" / "processed" / "chunks.json"

MAX_DOCUMENT_WORDS = 350


def _pipe_join(values: list[str]) -> str:
    if not values:
        return ""
    return "|" + "|".join(values) + "|"


def build_document_text(record: dict[str, Any], max_words: int = MAX_DOCUMENT_WORDS) -> str:
    """Build a single spoiler-free, vibe-enriched semantic document for one title."""
    title = record["title"]
    orig = record.get("original_title", "")
    title_header = f"{title} ({orig})" if orig and orig != title else title

    header_parts = [f"{title_header} ({record['release_year']}). {record['language']} {record['type']}"]
    if record.get("industry") and record["industry"] != record["language"]:
        header_parts.append(f"Industry: {record['industry']}.")
    else:
        header_parts[0] += "."

    core_lines = [" ".join(header_parts)]
    if record.get("mood"):
        core_lines.append(f"Mood: {', '.join(record['mood'])}.")
    if record.get("themes"):
        core_lines.append(f"Themes: {', '.join(record['themes'])}.")
    if record.get("intensity"):
        core_lines.append(f"Intensity: {record['intensity']}.")
    if record.get("watch_with"):
        core_lines.append(f"Watch with: {', '.join(record['watch_with'])}.")
    if record.get("genres"):
        core_lines.append(f"Genres: {', '.join(record['genres'])}.")
    if record.get("director_or_creator"):
        role = "Director" if record["type"] == "Movie" else "Creator"
        core_lines.append(f"{role}: {', '.join(record['director_or_creator'])}.")
    if record.get("top_cast"):
        core_lines.append(f"Cast: {', '.join(record['top_cast'])}.")

    narrative_lines = []
    if record.get("hook"):
        narrative_lines.append(f"Hook: {record['hook']}")
    if record.get("overview"):
        narrative_lines.append(f"Overview: {record['overview']}")

    keywords = list(record.get("keywords") or [])
    if not keywords:
        return "\n".join(core_lines + narrative_lines)

    # Fit within word budget by trimming trailing keywords first; never truncate hook/overview
    base_words = sum(len(line.split()) for line in (core_lines + narrative_lines))
    remaining_words = max(0, max_words - base_words - 2)
    kept_keywords: list[str] = []
    used = 0
    for kw in keywords:
        kw_words = len(kw.split()) + 1
        if used + kw_words > remaining_words:
            break
        kept_keywords.append(kw)
        used += kw_words

    lines = list(core_lines)
    if kept_keywords:
        lines.append(f"Keywords: {', '.join(kept_keywords)}.")
    lines.extend(narrative_lines)
    return "\n".join(lines)


def build_chroma_metadata(record: dict[str, Any]) -> dict[str, str | int | float | bool]:
    """Build flat ChromaDB-safe metadata (str, int, float, bool only; no None or lists)."""
    notes = set(record.get("content_notes") or [])
    watch_with = set(record.get("watch_with") or [])

    return {
        "title_id": str(record["title_id"]),
        "type": str(record["type"]),
        "title": str(record["title"]),
        "language": str(record["language"]),
        "industry": str(record["industry"]),
        "release_year": int(record["release_year"]) if record.get("release_year") is not None else -1,
        "era": str(record.get("era") or ""),
        "runtime_min": int(record["runtime_min"]) if record.get("runtime_min") is not None else -1,
        "length_bucket": str(record.get("length_bucket") or ""),
        "seasons": int(record["seasons"]) if record.get("seasons") is not None else -1,
        "episodes": int(record["episodes"]) if record.get("episodes") is not None else -1,
        "certification_in": str(record.get("certification_in") or "Unknown"),
        "intensity": str(record.get("intensity") or ""),
        "free_to_watch": bool(record.get("free_to_watch", False)),
        "rating": float(record["rating"]) if record.get("rating") is not None else -1.0,
        "vote_count": int(record["vote_count"]) if record.get("vote_count") is not None else 0,
        "popularity": float(record["popularity"]) if record.get("popularity") is not None else 0.0,
        "data_as_of": str(record.get("data_as_of") or ""),
        "genres": _pipe_join(record.get("genres") or []),
        "mood": _pipe_join(record.get("mood") or []),
        "themes": _pipe_join(record.get("themes") or []),
        "watch_with": _pipe_join(record.get("watch_with") or []),
        "content_notes": _pipe_join(record.get("content_notes") or []),
        "streaming_in": _pipe_join(record.get("streaming_in") or []),
        # Pre-computed boolean flags for fast strict filtering
        "ww_family": "Family" in watch_with,
        "ww_friends": "Friends" in watch_with,
        "ww_alone": "Alone" in watch_with,
        "ww_date": "Date" in watch_with,
        "ww_anyone": "Anyone" in watch_with,
        "has_violence": "Violence" in notes,
        "has_gore": "Gore" in notes,
        "has_drugs": "Drugs" in notes,
        "has_sexual_content": "Sexual content" in notes,
        "has_suicide_self_harm": "Suicide or self harm" in notes,
        "has_adults_only": "Adults only (A)" in notes,
    }


def generate_chunks(
    canonical_path: pathlib.Path = DEFAULT_CANONICAL_PATH,
    chunks_path: pathlib.Path = DEFAULT_CHUNKS_PATH,
) -> list[dict[str, Any]]:
    """Load canonical records, generate 3,000 entity-level chunks, and persist to JSON."""
    if not canonical_path.exists():
        raise FileNotFoundError(f"Canonical dataset not found: {canonical_path}")

    with open(canonical_path, "r", encoding="utf-8") as f:
        canonical: dict[str, dict[str, Any]] = json.load(f)

    chunks: list[dict[str, Any]] = []
    for title_id, record in canonical.items():
        chunks.append(
            {
                "id": title_id,
                "document": build_document_text(record),
                "metadata": build_chroma_metadata(record),
            }
        )

    chunks_path.parent.mkdir(parents=True, exist_ok=True)
    with open(chunks_path, "w", encoding="utf-8") as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)

    return chunks


def main() -> None:
    load_dotenv()
    canonical_path = pathlib.Path(os.getenv("CANONICAL_DATA_PATH", str(DEFAULT_CANONICAL_PATH)))
    if not canonical_path.is_absolute():
        canonical_path = ROOT_DIR / canonical_path

    chunks = generate_chunks(canonical_path=canonical_path, chunks_path=DEFAULT_CHUNKS_PATH)
    word_counts = [len(c["document"].split()) for c in chunks]
    print(f"Total chunks generated: {len(chunks)}")
    print(
        f"Word count min/median/max: {min(word_counts)} / "
        f"{sorted(word_counts)[len(word_counts)//2]} / {max(word_counts)}"
    )
    print(f"Saved chunks to: {DEFAULT_CHUNKS_PATH}")


if __name__ == "__main__":
    main()
