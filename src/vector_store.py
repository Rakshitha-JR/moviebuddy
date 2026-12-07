"""Shared configuration and access for MovieBuddy's persistent Chroma index."""

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CHROMA_DIR = ROOT_DIR / "data" / "chroma"
DEFAULT_CANONICAL_PATH = ROOT_DIR / "data" / "processed" / "titles_canonical.json"
COLLECTION_NAME = "movie_buddy_titles"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSION = 384


class VectorIndexUnavailableError(RuntimeError):
    """The configured Phase 3 index cannot serve a semantic query."""


def configured_path(name: str, default: Path) -> Path:
    value = os.getenv(name) or dotenv_values(ROOT_DIR / ".env").get(name)
    return ROOT_DIR / value if value else default


def open_vector_collection(chroma_dir: Path):
    """Open the built cosine collection without initializing an empty database."""
    if not (chroma_dir / "chroma.sqlite3").is_file():
        raise VectorIndexUnavailableError(
            f"Phase 3 index is missing at {chroma_dir}. "
            "Build it with python -m src.ingestion.build_vector_store."
        )

    try:
        import chromadb
    except ImportError as exc:
        raise VectorIndexUnavailableError(f"ChromaDB could not load: {exc}") from exc

    try:
        client = chromadb.PersistentClient(path=str(chroma_dir))
        collection = client.get_collection(name=COLLECTION_NAME, embedding_function=None)
    except (chromadb.errors.ChromaError, ValueError) as exc:
        raise VectorIndexUnavailableError(
            f"ChromaDB collection {COLLECTION_NAME!r} could not be opened at {chroma_dir}: {exc}"
        ) from exc
    metadata = collection.metadata or {}
    if metadata.get("hnsw:space") != "cosine":
        raise VectorIndexUnavailableError(
            f"ChromaDB collection {COLLECTION_NAME!r} is configured for the wrong distance metric."
        )
    stored_model = metadata.get("embedding_model")
    if stored_model and stored_model != EMBEDDING_MODEL:
        raise VectorIndexUnavailableError(f"ChromaDB collection {COLLECTION_NAME!r} uses embedding model {stored_model!r}.")
    return collection
