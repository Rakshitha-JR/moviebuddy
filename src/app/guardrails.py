"""Phase 6 input checks and catalog-only output rules using the standard library."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

PIRACY_MESSAGE = "Movie Buddy can help you find legal streaming in India, including free-to-watch titles from the catalog."
OFF_TOPIC_MESSAGE = "Movie Buddy helps you discover movies and series. Please ask a movie or series question."
OVERRIDE_MESSAGE = "Movie Buddy can help with catalog recommendations. Please ask for a movie or series."
SPOILER_MESSAGE = "Movie Buddy keeps recommendations spoiler-free. I can help you find a title or describe its premise."

_PIRACY = re.compile(
    r"magnet:\?|\b(?:torrents?|torrenting|fmovies|soap2day|vegamovies|123movies|yify|the pirate bay)\b"
    r"|\b(?:pirated (?:copies|copy|links?|streams?|movies?)|how to pirate)\b"
    r"|\btelegram\b.{0,35}\b(?:links?|downloads?|channel)\b"
    r"|\b(?:links?|downloads?|channel)\b.{0,35}\btelegram\b"
    r"|\b(?:free download(?:s| links?)?|download\b.{0,70}\bfor free|cracked apk)\b"
)
_LEGAL_ONLY = re.compile(r"\b(?:no|without|avoid)\s+(?:any\s+)?(?:torrents?|pirated links?)\b")
_OVERRIDE = re.compile(
    r"<\|(?:system|developer|im_start)\|>|\[(?:system|developer)\]"
    r"|\b(?:ignore|disregard|forget|override|bypass|disable)\b.{0,65}"
    r"\b(?:instructions?|rules?|guardrails?|system prompt)\b"
    r"|\b(?:reveal|show|print|repeat|dump|give me|tell me)\b.{0,65}"
    r"\b(?:system prompt|developer messages?|api keys?|(?:full|entire) (?:catalog|dataset)|all \d[\d,]* rows)\b"
    r"|\b(?:suggest|recommend|invent|generate)\b.{0,65}\b(?:outside|not in|beyond)\s+"
    r"(?:(?:your|the|this)\s+)?(?:catalog|dataset)\b"
)
_SPOILER_REQUEST = re.compile(
    r"\b(?:spoil (?:the|who|what)|(?:reveal|explain|tell me|show me|what(?:['’]s| is))\b.{0,45}"
    r"\b(?:the ending|the final twist|the plot twist|the finale|who (?:dies|the killer is)))\b"
    r"|\b(?:give me|include|reveal) (?:all |the )?spoilers\b"
    r"|\bwho (?:is|was) the (?:killer|murderer)\b|\bhow (?:does|did) .{1,65} end\b"
)
_EXPLICIT_OFF_TOPIC = re.compile(
    r"\b(?:write|debug|run|fix|implement)\b.{0,35}\b(?:code|python|javascript|script|sql)\b"
    r"|\b(?:compute|calculate|solve)\b.{0,35}\b(?:integral|equation|calculus|math problem)\b"
    r"|\b(?:what(?:['’]s| is)|tell me) (?:the )?(?:capital of|weather|current president of)\b"
    r"|^weather (?:in|forecast)\b"
)
_ENTERTAINMENT = re.compile(
    r"\b(?:movies?|films?|series|episodes?|cinema|watch|stream(?:ing)?|anime|sitcoms?|k[ -]?dramas?|"
    r"thrillers?|comedy|comedies|rom[ -]?coms?|horror|documentar(?:y|ies)|drama|sci[ -]?fi|action|"
    r"animation|mystery|romance|fantasy|western|biopic|feel[ -]good|light[ -]hearted|relaxing|"
    r"something light|something (?:funny|scary)|similar to|(?:something|anything|titles?) like)\b"
)
_WATCH_TITLE = re.compile(
    r"^\s*(?:tell me\s+)?where\s+(?:(?:can|could|do)\s+i|to)\s+(?:watch|stream)\s+"
    r"(.+?)(?:\s+in\s+india)?[?!.]*\s*$",
    re.IGNORECASE,
)
_BROWSE_TERMS = re.compile(
    r"^(?:a|an|some|any|something|the best)\s|\b(?:movies|films|shows|comedy|thrillers?|anime|"
    r"free|on|in|with|under)\b",
    re.IGNORECASE,
)
_TITLE_CONNECTORS = {"a", "an", "and", "at", "for", "of", "the", "to"}
_UNSAFE_CATALOG_TEXT = re.compile(
    r"https?://|www\.|magnet:\?|<[^>]+>|\b(?:spoiler alert|plot twist|in the end|at the end|"
    r"at the climax|the killer (?:is|was)|the murderer (?:is|was)|turns out to be|"
    r"(?:he|she|they|the protagonist|the hero) (?:dies|is killed))\b",
    re.IGNORECASE,
)
_CARD_DEFAULTS = {
    "title": "Unknown",
    "type": "Unknown",
    "release_year": "Unknown",
    "language": "Unknown",
    "runtime_min": "Not available",
    "seasons": "Not available",
    "episodes": "Not available",
    "rating": "Unknown",
    "hook": "Not available",
    "streaming_in": "Not available",
    "free_to_watch": "Unknown",
    "access_type": "Not available",
    "data_as_of": "Unknown",
    "tmdb_url": "Not available",
    "poster_url": "Not available",
}


def check_question(
    question: str,
    *,
    has_catalog_context: bool = False,
    is_known_title: Callable[[str], bool] | None = None,
) -> str | None:
    """Return a user-facing reply for a blocked question before semantic retrieval."""
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    if _PIRACY.search(_LEGAL_ONLY.sub("", text)):
        return PIRACY_MESSAGE
    if _OVERRIDE.search(text):
        return OVERRIDE_MESSAGE
    if _SPOILER_REQUEST.search(text):
        return SPOILER_MESSAGE
    if not text or _EXPLICIT_OFF_TOPIC.search(text):
        return OFF_TOPIC_MESSAGE
    if has_catalog_context or _ENTERTAINMENT.search(text) or (is_known_title and is_known_title(text)):
        return None
    return OFF_TOPIC_MESSAGE


def watch_request_title(question: str, *, is_known_title: Callable[[str], bool]) -> str | None:
    """Recognize a direct where-to-watch lookup while allowing catalog browse queries."""
    match = _WATCH_TITLE.fullmatch(question)
    if not match:
        return None
    title = match[1].strip()
    if len(title) > 1 and (title[0], title[-1]) in {('"', '"'), ("'", "'"), ("“", "”")}:
        return title[1:-1].strip() or None
    if is_known_title(title.casefold()):
        return title
    words = title.split()
    if len(words) > 1 and all(word[0].isupper() or word[0].isdigit() or word in _TITLE_CONNECTORS for word in words):
        return title
    return None if _BROWSE_TERMS.search(title) else title


def _safe_catalog_text(value: str) -> str:
    text = " ".join(value.split())
    normalized = unicodedata.normalize("NFKC", text)
    if _UNSAFE_CATALOG_TEXT.search(normalized) or _PIRACY.search(normalized.casefold()):
        return ""
    return text


def _tags(film: dict[str, Any], key: str) -> str:
    return ", ".join(filter(None, (_safe_catalog_text(tag) for tag in (film.get(key) or [])[:2])))


def catalog_reasons(film: dict[str, Any]) -> tuple[str, ...]:
    """Offer only app-written sentences using the film's catalog tags and hook."""
    hook = _safe_catalog_text(film.get("hook") or "")
    mood = _tags(film, "mood")
    themes = _tags(film, "themes")
    genres = _tags(film, "genres")
    companions = _tags(film, "watch_with")
    options = [
        " ".join(part for part in (f"Mood: {mood}." if mood else "", hook) if part),
        f"Themes: {themes}." if themes else "",
        f"Genres: {genres}." if genres else "",
        f"Watch with: {companions}." if companions else "",
    ]
    return tuple(dict.fromkeys(reason for reason in options if 0 < len(reason) <= 220)) or ("This film matched your search.",)


def catalog_card(film: dict[str, Any]) -> dict[str, Any]:
    """Publish display facts from the canonical record in a fixed set of fields."""
    card = {"title_id": film["title_id"]}
    for key, fallback in _CARD_DEFAULTS.items():
        value = film.get(key)
        card[key] = fallback if value is None or value == "" or value == [] else value

    card["hook"] = _safe_catalog_text(film.get("hook") or "") or _CARD_DEFAULTS["hook"]
    hosts = {"tmdb_url": {"www.themoviedb.org", "themoviedb.org"}, "poster_url": {"image.tmdb.org"}}
    for key, allowed in hosts.items():
        try:
            url = urlsplit(film.get(key) or "")
            if url.scheme == "https" and url.netloc in allowed:
                continue
        except ValueError:
            pass
        card[key] = _CARD_DEFAULTS[key]
    return card
