"""Phase 3: Embed all 3,000 chunks with FastEmbed (BAAI/bge-small-en-v1.5) and store in ChromaDB."""

from __future__ import annotations

import argparse
import json
import pathlib
from typing import Any

from src.vector_store import (
    COLLECTION_NAME,
    DEFAULT_CHROMA_DIR,
    EMBEDDING_DIMENSION,
    EMBEDDING_MODEL,
    ROOT_DIR,
    configured_path,
    open_vector_collection,
)

DEFAULT_CHUNKS_PATH = ROOT_DIR / "data" / "processed" / "chunks.json"


def build_vector_store(
    chunks_path: pathlib.Path = DEFAULT_CHUNKS_PATH,
    chroma_dir: pathlib.Path | None = None,
    batch_size: int = 64,
) -> int:
    """Embed every chunk using FastEmbed BGE-small (ONNX) and upsert into persistent ChromaDB."""
    import chromadb
    from fastembed import TextEmbedding

    if not chunks_path.exists():
        raise FileNotFoundError(f"Chunks file not found: {chunks_path}")

    with open(chunks_path, "r", encoding="utf-8") as f:
        chunks: list[dict[str, Any]] = json.load(f)

    if chroma_dir is None:
        chroma_dir = configured_path("CHROMA_DIR", DEFAULT_CHROMA_DIR)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    embedder = TextEmbedding(model_name=EMBEDDING_MODEL)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine", "embedding_model": EMBEDDING_MODEL},
        embedding_function=None,
    )

    total = len(chunks)
    for start in range(0, total, batch_size):
        batch = chunks[start : start + batch_size]
        ids = [item["id"] for item in batch]
        docs = [item["document"] for item in batch]
        metas = [item["metadata"] for item in batch]
        vectors = [vec.tolist() for vec in embedder.embed(docs, batch_size=batch_size)]
        collection.upsert(
            ids=ids,
            embeddings=vectors,
            documents=docs,
            metadatas=metas,
        )

    return collection.count()


def verify_vector_store(
    chunks_path: pathlib.Path = DEFAULT_CHUNKS_PATH,
    chroma_dir: pathlib.Path | None = None,
) -> int:
    """Verify every persisted vector and its title against the Phase 3 input."""
    import numpy as np

    if chroma_dir is None:
        chroma_dir = configured_path("CHROMA_DIR", DEFAULT_CHROMA_DIR)
    collection = open_vector_collection(chroma_dir)
    with chunks_path.open(encoding="utf-8") as f:
        chunks = json.load(f)

    expected = {item["id"]: item for item in chunks}
    if not expected or len(expected) != len(chunks) or collection.count() != len(expected):
        raise ValueError(f"Expected one stored vector per chunk ({len(chunks)} chunks).")

    ids = list(expected)
    for start in range(0, len(ids), 256):
        batch = ids[start : start + 256]
        rows = collection.get(ids=batch, include=["embeddings", "documents", "metadatas"])
        if set(rows["ids"]) != set(batch):
            raise ValueError("Some Phase 3 titles are missing from ChromaDB.")

        vectors = np.asarray(rows["embeddings"])
        if vectors.shape != (len(batch), EMBEDDING_DIMENSION) or not np.isfinite(vectors).all():
            raise ValueError("ChromaDB contains invalid embedding dimensions or values.")
        if not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4):
            raise ValueError("ChromaDB contains embeddings that are not unit-normalized.")

        for title_id, document, metadata in zip(rows["ids"], rows["documents"], rows["metadatas"], strict=True):
            item = expected[title_id]
            if document != item["document"] or metadata != item["metadata"]:
                raise ValueError(f"ChromaDB content differs from the source chunk for {title_id}.")

    return len(expected)


def search_family_thriller(
    query: str = "suspenseful family thriller",
    chroma_dir: pathlib.Path | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Query ChromaDB for a family-friendly thriller."""
    from fastembed import TextEmbedding

    if chroma_dir is None:
        chroma_dir = configured_path("CHROMA_DIR", DEFAULT_CHROMA_DIR)
    collection = open_vector_collection(chroma_dir)
    embedder = TextEmbedding(model_name=EMBEDDING_MODEL)

    query_vec = next(embedder.embed([query])).tolist()
    results = collection.query(
        query_embeddings=[query_vec],
        n_results=top_k,
        where={"ww_family": True},
        include=["metadatas", "distances", "documents"],
    )

    matches: list[dict[str, Any]] = []
    ids = results.get("ids", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]
    for tid, meta, dist in zip(ids, metas, dists):
        matches.append(
            {
                "title_id": tid,
                "title": meta.get("title"),
                "type": meta.get("type"),
                "release_year": meta.get("release_year"),
                "language": meta.get("language"),
                "genres": meta.get("genres"),
                "intensity": meta.get("intensity"),
                "certification_in": meta.get("certification_in"),
                "streaming_in": meta.get("streaming_in"),
                "score": round(1.0 - float(dist), 4),
            }
        )
    return matches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="Check the persisted index without rebuilding it.")
    args = parser.parse_args()
    chroma_dir = configured_path("CHROMA_DIR", DEFAULT_CHROMA_DIR)

    if not args.verify_only:
        count = build_vector_store(chroma_dir=chroma_dir)
        print(f"ChromaDB collection '{COLLECTION_NAME}' persisted at {chroma_dir} with {count} vectors.")
    count = verify_vector_store(chroma_dir=chroma_dir)
    print(f"Verified {count} persisted {EMBEDDING_DIMENSION}-dimensional embeddings at {chroma_dir}.")
    if args.verify_only:
        return

    results = search_family_thriller(chroma_dir=chroma_dir)
    print("Top family thriller results:")
    for item in results:
        print(json.dumps(item, ensure_ascii=False))


if __name__ == "__main__":
    main()
