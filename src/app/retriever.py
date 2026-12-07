"""Phase 4: Hybrid canonical pre-filtering, scoped ChromaDB ranking, and zero-match advisor."""

from __future__ import annotations

import json
import math
import pathlib
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Callable

from src.app.guardrails import check_question, watch_request_title
from src.vector_store import (
    DEFAULT_CANONICAL_PATH,
    DEFAULT_CHROMA_DIR,
    EMBEDDING_MODEL,
    VectorIndexUnavailableError,
    configured_path,
    open_vector_collection,
)

MAX_RECOMMENDATIONS = 5

LANGUAGE_ALIASES: dict[str, str] = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "korean": "Korean",
    "kdrama": "Korean",
    "k-drama": "Korean",
    "japanese": "Japanese",
    "anime": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

PLATFORM_ALIASES: dict[str, str] = {
    "jiohotstar": "JioHotstar",
    "jio hotstar": "JioHotstar",
    "hotstar": "JioHotstar",
    "disney+ hotstar": "JioHotstar",
    "disney hotstar": "JioHotstar",
    "amazon prime video": "Amazon Prime Video",
    "prime video": "Amazon Prime Video",
    "amazon prime": "Amazon Prime Video",
    "netflix": "Netflix",
    "vi movies and tv": "Vi Movies and TV",
    "zee5": "ZEE5",
    "sun nxt": "Sun NXT",
    "sonyliv": "SonyLIV",
    "sony liv": "SonyLIV",
    "mx player": "MX Player",
    "lionsgate play": "Lionsgate Play",
    "manoramamax": "ManoramaMAX",
    "manorama max": "ManoramaMAX",
    "crunchyroll": "Crunchyroll",
    "aha": "aha",
    "mubi": "MUBI",
    "shemaroome": "ShemarooMe",
    "apple tv": "Apple TV",
    "apple tv+": "Apple TV",
    "hungama play": "Hungama Play",
    "youtube": "YouTube",
}

AVOID_NOTE_PATTERNS: list[tuple[str, str]] = [
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?(?:graphic\s+)?violence\b", "Violence"),
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?gore\b", "Gore"),
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?drugs?\b", "Drugs"),
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?(?:sexual\s+content|nudity|sex)\b", "Sexual content"),
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?(?:suicide|self[\s-]harm)\b", "Suicide or self harm"),
    (r"\b(?:no|avoid|without)\s+(?:any\s+)?(?:adults?\s+only|a[\s-]rated|18\+)\b", "Adults only (A)"),
]

SIMILAR_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:similar\s+to|like)\s+[\"']?([A-Za-z0-9][A-Za-z0-9\s:.'&-]{1,60}?)[\"']?(?:\s+(?:in|on|with|under|for|from|after|before)\b|[?.!,]|$)", re.I),
]

GENRE_PATTERNS = {
    "Comedy": r"comed(?:y|ies)|rom[ -]?coms?",
    "Mystery": r"myster(?:y|ies)",
    "Thriller": r"thrillers?",
    "Horror": r"horror",
    "Science Fiction": r"science fiction|sci[ -]?fi",
    "Animation": r"animated|animation",
    "Documentary": r"documentar(?:y|ies)",
    "Drama": r"dramas?",
    "Fantasy": r"fantasy",
    "Action": r"action",
    "Romance": r"romance|rom[ -]?coms?",
    "Crime": r"crime",
    "Adventure": r"adventures?",
}


@dataclass
class QueryFilters:
    """Structured filters extracted from a natural language query."""

    semantic_query: str
    languages: list[str] = field(default_factory=list)
    title_type: str | None = None
    min_year: int | None = None
    max_year: int | None = None
    eras: list[str] = field(default_factory=list)
    min_runtime_min: int | None = None
    max_runtime_min: int | None = None
    platforms: list[str] = field(default_factory=list)
    free_to_watch: bool | None = None
    certifications: list[str] = field(default_factory=list)
    exclude_adult_cert: bool = False
    intensity: str | None = None
    avoid_content_notes: list[str] = field(default_factory=list)
    watch_with: list[str] = field(default_factory=list)
    similar_to_title: str | None = None
    genres: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    max_runtime_exclusive: bool = False


@dataclass
class RetrievalResult:
    """Output of the Phase 4 retrieval pipeline."""

    query: str
    filters: QueryFilters
    candidates: list[dict[str, Any]]
    total_filtered_count: int
    relaxation_suggestions: list[str] = field(default_factory=list)
    seed_title_matched: str | None = None
    seed_title_missing: str | None = None
    similarity_scores: dict[str, float] = field(default_factory=dict)
    guardrail_message: str | None = None
    direct_lookup: bool = False


def load_canonical(canonical_path: pathlib.Path | None = None) -> dict[str, dict[str, Any]]:
    if canonical_path is None:
        canonical_path = configured_path("CANONICAL_DATA_PATH", DEFAULT_CANONICAL_PATH)
    with open(canonical_path, encoding="utf-8") as stream:
        return json.load(stream)


def parse_query(query: str) -> QueryFilters:
    """Extract semantic query, similar-title seed, and 10 strict metadata filters."""
    cleaned = " ".join(query.strip().split())
    lower = cleaned.lower()
    qf = QueryFilters(semantic_query=cleaned)

    # 1. Languages (OR across multiple mentioned languages)
    seen_langs: set[str] = set()
    for alias, canonical_lang in LANGUAGE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower) and canonical_lang not in seen_langs:
            seen_langs.add(canonical_lang)
            qf.languages.append(canonical_lang)

    # 2. Movie or Series
    has_series = bool(re.search(r"\b(?:series|web\s*series|tv\s*show|shows|seasons?|episodes?)\b", lower))
    has_movie = bool(re.search(r"\b(?:movies?|films?|cinema)\b", lower))
    if has_series and not has_movie:
        qf.title_type = "Series"
    elif has_movie and not has_series:
        qf.title_type = "Movie"

    # 3. Release year or era
    for era_match in re.finditer(r"\b((?:19|20)\d0)s\b", lower):
        era = f"{era_match.group(1)}s"
        if era not in qf.eras:
            qf.eras.append(era)
    if not qf.eras:
        short_era = re.search(r"\b([5-9]0)s\b", lower)
        if short_era:
            qf.eras.append(f"19{short_era.group(1)}s")

    after_yr = re.search(r"\b(?:after|since|from)\s+((?:19|20)\d{2})\b", lower)
    before_yr = re.search(r"\b(?:before|until|pre)\s+((?:19|20)\d{2})\b", lower)
    if after_yr:
        qf.min_year = int(after_yr.group(1))
    if before_yr:
        qf.max_year = int(before_yr.group(1))

    # 4. Runtime
    under_hr = re.search(r"\b(under|below|less\s+than|within|max)\s+(?:(\d+(?:\.\d+)?)|two|one)\s*(?:hrs?|hours?)\b", lower)
    if under_hr:
        raw_hr = under_hr.group(2)
        hours = Decimal(raw_hr) if raw_hr else (2 if "two" in under_hr.group(0) else 1)
        minutes = hours * 60
        qf.max_runtime_exclusive = under_hr.group(1) not in {"within", "max"}
        qf.max_runtime_min = math.ceil(minutes) if qf.max_runtime_exclusive else math.floor(minutes)

    under_min = re.search(r"\b(under|below|less\s+than|within|max)\s+(\d+)\s*(?:mins?|minutes?)\b", lower)
    if under_min:
        qf.max_runtime_min = int(under_min.group(2))
        qf.max_runtime_exclusive = under_min.group(1) not in {"within", "max"}

    over_hr = re.search(r"\b(?:over|above|more\s+than|at\s+least)\s+(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)\b", lower)
    if over_hr:
        qf.min_runtime_min = int(Decimal(over_hr.group(1)) * 60)

    if re.search(r"\bshort\s+episodes\b", lower):
        qf.title_type = qf.title_type or "Series"
        if qf.max_runtime_min is None or qf.max_runtime_min > 30:
            qf.max_runtime_min = 30
            qf.max_runtime_exclusive = False

    # 5. Streaming platforms (longest alias match first to avoid partial overlap)
    seen_plats: set[str] = set()
    for alias in sorted(PLATFORM_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            plat = PLATFORM_ALIASES[alias]
            if plat not in seen_plats:
                seen_plats.add(plat)
                qf.platforms.append(plat)

    # 6. Free-to-watch
    if re.search(r"\b(?:free\s+to\s+watch|watch\s+(?:it\s+)?for\s+free|free\s+movies?|free\s+series)\b", lower):
        qf.free_to_watch = True

    # 7. Age certificate
    if re.search(r"\b(?:u\s+rated|certificate\s+u\b|u\s+certificate)\b", lower):
        qf.certifications.append("U")
    if re.search(r"\b(?:no\s+a[\s-]rated|avoid\s+a[\s-]rated|no\s+adults?\s+only|family[\s-]friendly)\b", lower):
        qf.exclude_adult_cert = True

    # 8. Content intensity
    if re.search(r"\b(?:light[\s-]hearted|light\b|relaxing|feel[\s-]good|easy\s+watch)\b", lower) and not re.search(r"\bnot\s+light\b", lower):
        qf.intensity = "Light"
    elif re.search(r"\bheavy\b", lower) and not re.search(r"\b(?:no|not|avoid)\s+heavy\b", lower):
        qf.intensity = "Heavy"
    elif re.search(r"\bmedium\s+intensity\b", lower):
        qf.intensity = "Medium"

    # 9. Content to avoid
    for pattern, note in AVOID_NOTE_PATTERNS:
        if re.search(pattern, lower) and note not in qf.avoid_content_notes:
            qf.avoid_content_notes.append(note)
            if note == "Adults only (A)":
                qf.exclude_adult_cert = True

    # 10. Viewing companions
    companion_map = [
        (r"\b(?:family|family[\s-]friendly|parents|kids|children)\b", "Family"),
        (r"\b(?:friends|buddies|gang|squad)\b", "Friends"),
        (r"\b(?:alone|solo|by\s+myself)\b", "Alone"),
        (r"\b(?:date|date\s+night|partner|girlfriend|boyfriend|spouse)\b", "Date"),
    ]
    for pattern, comp in companion_map:
        if re.search(pattern, lower) and comp not in qf.watch_with:
            qf.watch_with.append(comp)

    # Similar-title seed extraction
    genre_query = lower
    for pat in SIMILAR_PATTERNS:
        m = pat.search(cleaned)
        if m:
            candidate_seed = m.group(1).strip()
            if candidate_seed and candidate_seed.lower() not in {"this", "that", "it"}:
                qf.similar_to_title = candidate_seed
                genre_query = (cleaned[:m.start(1)] + cleaned[m.end(1):]).lower()
                break

    # Only positive genre mentions outside a similar-title seed become filters.
    for genre, aliases in GENRE_PATTERNS.items():
        for match in re.finditer(rf"\b(?:{aliases})\b", genre_query):
            if not re.search(r"\b(?:no|not|avoid|without)\s+(?:any\s+)?$", genre_query[:match.start()]):
                qf.genres.append(genre)
                break
    if re.search(r"\babout\s+friendship\b", genre_query):
        qf.themes.append("Friendship")

    return qf


def matches_filters(record: dict[str, Any], qf: QueryFilters) -> bool:
    """Strictly evaluate whether a canonical title record satisfies all active filters."""
    if qf.languages and record.get("language") not in qf.languages:
        return False

    if qf.title_type and record.get("type") != qf.title_type:
        return False
    genres = set(record.get("genres") or [])
    if "Action & Adventure" in genres:
        genres.update(("Action", "Adventure"))
    if "Sci-Fi & Fantasy" in genres:
        genres.update(("Science Fiction", "Fantasy"))
    if qf.genres and not set(qf.genres).issubset(genres):
        return False
    if qf.themes and not set(qf.themes).issubset(record.get("themes") or []):
        return False

    year = record.get("release_year")
    if qf.min_year is not None and (year is None or year < qf.min_year):
        return False
    if qf.max_year is not None and (year is None or year > qf.max_year):
        return False
    if qf.eras and record.get("era") not in qf.eras:
        return False

    runtime = record.get("runtime_min")
    if qf.max_runtime_min is not None:
        if runtime is None or runtime > qf.max_runtime_min:
            return False
        if qf.max_runtime_exclusive and runtime == qf.max_runtime_min:
            return False
    if qf.min_runtime_min is not None and (runtime is None or runtime < qf.min_runtime_min):
        return False

    if qf.platforms:
        rec_platforms = set(record.get("streaming_in") or [])
        if not rec_platforms.intersection(qf.platforms):
            return False

    if qf.free_to_watch is True and not record.get("free_to_watch"):
        return False

    cert = record.get("certification_in") or "Unknown"
    if qf.certifications and cert not in qf.certifications:
        return False
    if qf.exclude_adult_cert and cert == "A":
        return False

    if qf.intensity and record.get("intensity") != qf.intensity:
        return False

    if qf.avoid_content_notes:
        rec_notes = set(record.get("content_notes") or [])
        if rec_notes.intersection(qf.avoid_content_notes):
            return False

    if qf.watch_with:
        rec_ww = set(record.get("watch_with") or [])
        # 'Anyone' is compatible with any companion group
        if "Anyone" not in rec_ww and not rec_ww.intersection(qf.watch_with):
            return False

    return True


def suggest_filter_relaxations(
    records: list[dict[str, Any]],
    qf: QueryFilters,
) -> list[str]:
    """Identify which individual filter relaxations yield > 0 matches (never silent)."""
    suggestions: list[str] = []
    checks: list[tuple[str, dict[str, Any]]] = []

    if qf.free_to_watch is True:
        checks.append(("Remove the 'free to watch' requirement", {"free_to_watch": None}))
    if qf.platforms:
        checks.append((f"Broaden streaming platforms beyond {', '.join(qf.platforms)}", {"platforms": []}))
    if qf.max_runtime_min is not None:
        limit = "<" if qf.max_runtime_exclusive else "<="
        checks.append((f"Increase maximum runtime (currently {limit} {qf.max_runtime_min} min)", {"max_runtime_min": None}))
    if qf.genres:
        checks.append((f"Broaden genres beyond {', '.join(qf.genres)}", {"genres": []}))
    if qf.themes:
        checks.append((f"Broaden themes beyond {', '.join(qf.themes)}", {"themes": []}))
    if qf.languages:
        checks.append((f"Allow additional languages beyond {', '.join(qf.languages)}", {"languages": []}))
    if qf.intensity:
        checks.append((f"Relax content intensity (currently '{qf.intensity}')", {"intensity": None}))
    if qf.watch_with:
        checks.append((f"Relax viewing companion filter ({', '.join(qf.watch_with)})", {"watch_with": []}))
    if qf.title_type:
        checks.append((f"Include both Movies and Series (currently '{qf.title_type}')", {"title_type": None}))
    if qf.eras or qf.min_year or qf.max_year:
        checks.append(("Expand release year / era range", {"eras": [], "min_year": None, "max_year": None}))
    if qf.certifications:
        checks.append((f"Relax age certificate filter ({', '.join(qf.certifications)})", {"certifications": []}))

    for label, overrides in checks:
        relaxed = QueryFilters(**{**qf.__dict__, **overrides})
        cnt = sum(1 for r in records if matches_filters(r, relaxed))
        if cnt > 0:
            suggestions.append(f"{label} ({cnt} matching titles)")

    if not suggestions:
        suggestions.append("Try broadening multiple filters together (e.g., language, runtime, and platform).")
    return suggestions


class MovieBuddyRetriever:
    """Hybrid canonical pre-filter + scoped ChromaDB cosine similarity retriever."""

    def __init__(
        self,
        canonical_path: pathlib.Path | None = None,
        chroma_dir: pathlib.Path | None = None,
        similarity_fn: Callable[[str, list[str]], dict[str, float]] | None = None,
    ) -> None:
        self.canonical = load_canonical(canonical_path)
        self.records: list[dict[str, Any]] = list(self.canonical.values())
        self.chroma_dir = chroma_dir if chroma_dir is not None else configured_path("CHROMA_DIR", DEFAULT_CHROMA_DIR)
        self._similarity_fn = similarity_fn
        self._embedder = None
        self._collection = None

    def _ensure_vector_backend(self) -> None:
        if self._embedder is not None and self._collection is not None:
            return

        collection = open_vector_collection(self.chroma_dir)
        count = collection.count()
        if not count or count < len(self.canonical):
            raise VectorIndexUnavailableError(
                f"Phase 3 index at {self.chroma_dir} has {count} vectors for {len(self.canonical)} catalog titles."
            )
        try:
            from fastembed import TextEmbedding

            self._embedder = TextEmbedding(model_name=EMBEDDING_MODEL)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            raise VectorIndexUnavailableError(f"FastEmbed could not load: {exc}") from exc

        self._collection = collection

    def prepare(self) -> None:
        """Load and check the search index before serving concurrent requests."""
        if self._similarity_fn is None:
            self._ensure_vector_backend()

    def _compute_cosine_scores(self, query_text: str, candidate_ids: list[str]) -> dict[str, float]:
        if self._similarity_fn is not None:
            return self._similarity_fn(query_text, candidate_ids)

        self._ensure_vector_backend()
        assert self._embedder is not None and self._collection is not None
        query_vec = next(self._embedder.embed([query_text])).tolist()
        requested_count = min(len(candidate_ids), 200)
        res = self._collection.query(
            query_embeddings=[query_vec],
            n_results=requested_count,
            where={"title_id": {"$in": candidate_ids}},
            include=["distances"],
        )
        ids = res.get("ids", [[]])[0]
        distances = res.get("distances", [[]])[0]
        allowed = set(candidate_ids)
        scores = {tid: 1.0 - float(distance) for tid, distance in zip(ids, distances) if tid in allowed}
        if len(scores) != requested_count:
            raise VectorIndexUnavailableError(
                f"ChromaDB returned {len(scores)} eligible vectors (expected {requested_count}). "
                "Verify the Phase 3 index against the current catalog."
            )
        return scores

    def find_seed_title(self, title_query: str) -> dict[str, Any] | None:
        """Resolve a seed title by exact or partial case-insensitive match, breaking ties by vote_count."""
        target = title_query.strip().lower()
        exact = [r for r in self.records if r["title"].lower() == target or r.get("original_title", "").lower() == target]
        if exact:
            return max(exact, key=lambda r: (r.get("vote_count") or 0, r.get("popularity") or 0.0))

        partial = [r for r in self.records if target in r["title"].lower()]
        if partial:
            return max(partial, key=lambda r: (r.get("vote_count") or 0, r.get("popularity") or 0.0))
        return None

    def _is_known_title(self, title: str) -> bool:
        target = title.strip(' "\'“”')
        return any(
            target in (record["title"].casefold(), (record.get("original_title") or "").casefold())
            for record in self.records
        )

    def retrieve(
        self,
        query: str,
        top_k: int = MAX_RECOMMENDATIONS,
        filters_override: QueryFilters | None = None,
        *,
        default_title_type: str | None = None,
    ) -> RetrievalResult:
        """Execute strict filtering, similar-title resolution, and scoped similarity ranking."""
        top_k = min(max(1, top_k), MAX_RECOMMENDATIONS)
        qf = filters_override or parse_query(query)
        blocked = check_question(
            query,
            has_catalog_context=filters_override is not None,
            is_known_title=self._is_known_title,
        )
        if blocked:
            return RetrievalResult(query, qf, [], 0, guardrail_message=blocked)

        watch_title = watch_request_title(query, is_known_title=self._is_known_title)
        if watch_title and filters_override is None:
            match = self.find_seed_title(watch_title) if self._is_known_title(watch_title.casefold()) else None
            if match is None:
                return RetrievalResult(query, qf, [], 0, seed_title_missing=watch_title)
            return RetrievalResult(query, QueryFilters(semantic_query=query), [match], 1, direct_lookup=True)

        if qf.title_type is None and default_title_type:
            qf = replace(qf, title_type=default_title_type)

        seed_matched: str | None = None
        seed_missing: str | None = None
        excluded_ids: set[str] = set()
        semantic_text = qf.semantic_query

        if qf.similar_to_title:
            seed_rec = self.find_seed_title(qf.similar_to_title)
            if seed_rec is None:
                return RetrievalResult(
                    query=query,
                    filters=qf,
                    candidates=[],
                    total_filtered_count=0,
                    relaxation_suggestions=[],
                    seed_title_missing=qf.similar_to_title,
                )
            seed_matched = seed_rec["title"]
            excluded_ids.add(seed_rec["title_id"])
            semantic_text = (
                f"{seed_rec.get('mood', [])} {seed_rec.get('themes', [])} "
                f"{seed_rec.get('genres', [])} {seed_rec.get('hook', '')} {seed_rec.get('overview', '')}"
            )

        filtered = [
            r
            for r in self.records
            if r["title_id"] not in excluded_ids and matches_filters(r, qf)
        ]

        if not filtered:
            return RetrievalResult(
                query=query,
                filters=qf,
                candidates=[],
                total_filtered_count=0,
                relaxation_suggestions=suggest_filter_relaxations(self.records, qf),
                seed_title_matched=seed_matched,
                seed_title_missing=seed_missing,
            )

        candidate_ids = [r["title_id"] for r in filtered]
        sim_scores = self._compute_cosine_scores(semantic_text, candidate_ids)

        def _rank_key(rec: dict[str, Any]) -> tuple[float, float]:
            sim = sim_scores[rec["title_id"]]
            rating = (rec.get("rating") or 0.0) / 10.0
            votes = math.log1p(rec.get("vote_count") or 0) / 11.0
            quality = 0.6 * rating + 0.4 * votes
            combined = 0.85 * sim + 0.15 * quality
            return (combined, float(rec.get("popularity") or 0.0))

        scored = [r for r in filtered if r["title_id"] in sim_scores]
        ranked = sorted(scored, key=_rank_key, reverse=True)[:top_k]
        return RetrievalResult(
            query=query,
            filters=qf,
            candidates=ranked,
            total_filtered_count=len(filtered),
            seed_title_matched=seed_matched,
            seed_title_missing=seed_missing,
            similarity_scores={r["title_id"]: sim_scores[r["title_id"]] for r in ranked},
        )
