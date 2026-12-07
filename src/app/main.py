"""Serve the Stitch UI and Movie Buddy's guarded chat API."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from threading import Lock
from typing import Annotated, Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from src.app.groq_client import FilmRecommendation, MovieBuddyGenerator, SEARCH_UNAVAILABLE_MESSAGE
from src.app.retriever import MovieBuddyRetriever, QueryFilters
from src.vector_store import ROOT_DIR, VectorIndexUnavailableError

UI_DIR = ROOT_DIR / "UI"
logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ChatResponse(BaseModel):
    query: str
    message: str
    state: Literal["results", "empty", "refusal", "error"]
    filters: list[str] = Field(default_factory=list)
    recommendations: list[FilmRecommendation] = Field(default_factory=list)
    relaxation_suggestions: list[str] = Field(default_factory=list)


def applied_filters(filters: QueryFilters) -> list[str]:
    groups = (
        ("Language", filters.languages, " or "),
        ("Genre", filters.genres, ", "),
        ("Theme", filters.themes, ", "),
        ("Era", filters.eras, " or "),
        ("Platform", filters.platforms, " or "),
        ("Certificate", filters.certifications, " or "),
        ("Watch with", filters.watch_with, " or "),
        ("Avoid", filters.avoid_content_notes, ", "),
    )
    labels = [f"{name}: {sep.join(values)}" for name, values, sep in groups if values]
    if filters.title_type:
        labels.insert(0, filters.title_type)
    if filters.intensity:
        labels.append(f"Intensity: {filters.intensity}")
    if filters.min_year is not None:
        labels.append(f"Released from {filters.min_year}")
    if filters.max_year is not None:
        labels.append(f"Released through {filters.max_year}")
    if filters.min_runtime_min is not None:
        labels.append(f"At least {filters.min_runtime_min} min")
    if filters.max_runtime_min is not None:
        prefix = "Under" if filters.max_runtime_exclusive else "Up to"
        labels.append(f"{prefix} {filters.max_runtime_min} min")
    if filters.free_to_watch:
        labels.append("Free to watch")
    if filters.exclude_adult_cert:
        labels.append("Exclude A certificate")
    if filters.similar_to_title:
        labels.append(f"Similar to {filters.similar_to_title}")
    return labels


def create_app(
    retriever_factory: Callable[[], MovieBuddyRetriever] = MovieBuddyRetriever,
    generator_factory: Callable[[], MovieBuddyGenerator] = MovieBuddyGenerator,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        retriever = retriever_factory()
        generator = generator_factory()
        app.state.retriever = retriever
        app.state.generator = generator
        app.state.retrieval_lock = Lock()
        try:
            retriever.prepare()
            app.state.search_ready = True
        except VectorIndexUnavailableError as exc:
            logger.error("Movie Buddy search unavailable at startup: %s", exc)
            app.state.search_ready = False
        try:
            yield
        finally:
            generator.close()

    app = FastAPI(title="Movie Buddy", lifespan=lifespan)
    app.mount("/assets", StaticFiles(directory=UI_DIR / "assets"), name="assets")

    @app.get("/", response_class=FileResponse, include_in_schema=False)
    @app.get("/index.html", response_class=FileResponse, include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(UI_DIR / "index.html", media_type="text/html")

    @app.get("/health")
    def health(request: Request, response: Response) -> dict:
        ready = request.app.state.search_ready
        if not ready:
            response.status_code = 503
        return {"status": "ok" if ready else "unavailable", "catalog_count": len(request.app.state.retriever.canonical),
                "model_ready": ready}

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, request: Request, response: Response) -> ChatResponse:
        state = request.app.state
        try:
            with state.retrieval_lock:
                result = state.retriever.retrieve(body.query, default_title_type="Movie")
                if result.similarity_scores:
                    state.search_ready = True
        except VectorIndexUnavailableError as exc:
            logger.error("Movie Buddy retrieval unavailable: %s", exc)
            state.search_ready = False
            response.status_code = 503
            return ChatResponse(query=body.query, message=SEARCH_UNAVAILABLE_MESSAGE, state="error")

        include_series = result.filters.title_type == "Series" or result.direct_lookup
        generated = state.generator.generate(result, canonical=state.retriever.canonical, include_series=include_series)
        count = len(generated.recommendations)
        if result.guardrail_message:
            reply_state, message = "refusal", result.guardrail_message
        elif not count:
            reply_state, message = "empty", generated.message or "No titles in the Movie Buddy catalog match your filters."
        elif result.direct_lookup:
            reply_state, message = "results", "Here’s what the catalog lists for this title in India."
        else:
            title_label = "series" if result.filters.title_type == "Series" else ("film" if count == 1 else "films")
            verb = "fits" if count == 1 else "fit"
            reply_state, message = "results", f"I found {count} {title_label} that {verb} your filters."

        return ChatResponse(
            query=body.query,
            message=message,
            state=reply_state,
            filters=[] if result.guardrail_message else applied_filters(result.filters),
            recommendations=generated.recommendations,
            relaxation_suggestions=generated.relaxation_suggestions,
        )

    return app


app = create_app()
