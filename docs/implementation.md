# Movie Buddy – Phased Implementation Plan

> **Source Documents:** [problemStatement.md](file:///c:/Users/Rakshitha%20JR/OneDrive/Desktop/moviebuddy/docs/problemStatement.md) | [architecture.md](file:///c:/Users/Rakshitha%20JR/OneDrive/Desktop/moviebuddy/docs/architecture.md)  
> **Rule:** Execute phases **0 through 9 sequentially**. Each phase must pass its **Exit Criteria** before starting the next phase.

---

## 1. Free-Only Stack & Operational Limits

Every phase must stay strictly within these **zero-cost** tools, models, and hosting limits:

| Layer | Free Tool / Model | Hard Limits & Constraints |
|---|---|---|
| **Runtime** | Python `3.11` | Lightweight dependencies only; **no PyTorch**, **no Sentence Transformers**. |
| **Embeddings** | `FastEmbed` (`BAAI/bge-small-en-v1.5`, ONNX Runtime) | CPU-only, 384-dim vectors, 512-token context window, `~120–160 MB` RAM when loaded as a singleton. |
| **Vector Database** | `ChromaDB` (local persistent) | Pre-built offline (`3,000` records); read-only at runtime (`~50–80 MB` RAM). |
| **LLM** | `Groq` free tier | `GROQ_API_KEY` in `.env` (never committed). Keep prompts compact (`<= 5` candidate summaries), handle `429` rate limits / timeouts with deterministic fallback. |
| **Web & UI** | `FastAPI` + `Uvicorn` (`--workers 1`) + HTML/CSS/Vanilla JS | Single worker process to avoid duplicating ONNX/ChromaDB in memory; no paid UI kits or heavy build servers. |
| **Hosting** | `Render` free web service | **`<= 512 MB RAM`** ceiling, **`< 5 s`** warm response time, public Render HTTPS URL. |
| **Data** | `data/movie_buddy_starter_3000.xlsx` only | Fixed 3,000-title catalog; no external movie APIs, no web scraping, no user accounts/history. |

```mermaid
flowchart LR
    P0["Phase 0<br/>Setup"] --> P1["Phase 1<br/>Load & Clean"]
    P1 --> P2["Phase 2<br/>Chunking"]
    P2 --> P3["Phase 3<br/>Embeddings & ChromaDB"]
    P3 --> P4["Phase 4<br/>Retrieval"]
    P4 --> P5["Phase 5<br/>Groq Generation"]
    P5 --> P6["Phase 6<br/>Guardrails"]
    P6 --> P7["Phase 7<br/>UI"]
    P7 --> P8["Phase 8<br/>Testing"]
    P8 --> P9["Phase 9<br/>Deploy on Render"]
```

---

## 2. Sequential Implementation Phases

---

### Phase 0: Setup

**Goal:** Establish a clean, reproducible Python 3.11 project skeleton, `.env` secret management, and lightweight free-tier dependencies without PyTorch or Sentence Transformers.

**Tasks:**
1. Verify Python `3.11` environment and create a local virtual environment (`.venv`).
2. Create project structure separating offline ingestion from online runtime:
   - `src/ingestion/` (Phases 1–3 scripts)
   - `src/app/` (FastAPI backend, retrieval, Groq client, guardrails, static UI)
   - `data/processed/` (cleaned canonical JSON & persistent ChromaDB directory)
   - `tests/` (unit, guardrail, and 20-question evaluation suite)
3. Pin minimal free dependencies in `requirements.txt` (`fastapi`, `uvicorn`, `fastembed`, `chromadb`, `groq`, `python-dotenv`, `pydantic`, `pytest`; optionally `openpyxl` only if `.xlsx` workbook is restored). Explicitly exclude `torch` and `sentence-transformers`.
4. Create `.env.example` (`GROQ_API_KEY=`, `CHROMA_DIR=`, `CANONICAL_DATA_PATH=`, `GROQ_MODEL=`), local `.env`, and `.gitignore` (ignoring `.env`, `.venv`, `__pycache__/`).

**Exit Criteria:**
- `python --version` reports `3.11.x` and all `requirements.txt` packages install cleanly with zero `torch` / `sentence-transformers` packages present.
- `.gitignore` excludes `.env` and `git status` confirms no secrets are tracked.
- Smoke import test (`fastapi`, `fastembed`, `chromadb`, `groq`) exits with code `0`.

---

### Phase 1: Load and Clean the Data

**Goal:** Parse `data/movie_buddy_starter_3000.xlsx` accurately into a validated, normalized 3,000-title canonical store (`data/processed/titles_canonical.json`) while handling the current TSV-vs-`.xlsx` format discrepancy transparently.

**Tasks:**
1. Implement format detection in the loader:
   - Check magic bytes (`PK\x03\x04` for OOXML `.xlsx` vs. UTF-8 TSV).
   - Parse the current TSV file using `csv.DictReader(..., delimiter="\t")` (preserving quoted multi-line `overview` fields); support 4-sheet `.xlsx` (`Titles` + `Where to watch` join for `platform_group` and `access_type`) if the multi-sheet file is supplied later.
2. Clean and normalize all 39 columns across all 3,000 records:
   - Strip leading/trailing whitespace on all string fields (fixes `'UA '` -> `'UA'` in `certification_in`).
   - Map empty `certification_in` (1,226 rows) to `'Unknown'`.
   - Parse typed numerics/booleans (`release_year`, `runtime_min`, `seasons`, `episodes`, `binge_hours`, `rating`, `vote_count`, `popularity`, `free_to_watch`, `has_plot`) preserving empty values as `None` so UI/formatters render `Unknown` or `Not available`.
   - Tokenize multi-value CSV fields (`genres`, `keywords`, `mood`, `themes`, `watch_with`, `content_notes`, `streaming_in`) into clean string lists.
   - Derive `access_type` fallback (`free` when `free_to_watch == TRUE`; otherwise `Subscription / Paid (see TMDB watch page)` until `Where to watch` is available).
3. Persist `data/processed/titles_canonical.json` keyed by `title_id` (`m_<id>` / `tv_<id>`) and generate a dataset quality summary log.

**Exit Criteria:**
- Exactly `3,000` unique `title_id` records loaded (`2,477` Movies, `523` Series) with zero malformed rows.
- Zero empty or trailing-whitespace `certification_in` values (`1,226` mapped to `Unknown`, `'UA '` normalized to `'UA'`).
- Automated Phase 1 unit tests pass, verifying numeric ranges (`release_year` `1936–2026`, `rating` `1.0–10.0`), 10 languages, 17 Indian platforms, and lossless preservation of `hook`, `overview`, `tmdb_url`, `watch_page_url`, and `data_as_of` (`2026-11-21`).

---

### Phase 2: Chunking

**Chosen Strategy:** **Single Entity-Level Structured Document per `title_id` (1:1 Chunking)**
- **Why this pick:** Profiling `data/processed/titles_canonical.json` shows `search_text` is `10`–`184` words (median `61`) and `overview` is `6`–`173` words (median `35`), so every title fits comfortably inside `BAAI/bge-small-en-v1.5`'s `512`-token window (~`< 300` tokens max) without splitting narrative context, inflating the `3,000`-vector index, or needing post-retrieval deduplication. Furthermore, raw `search_text` omits `mood`, `themes`, `intensity`, `watch_with`, `director_or_creator`, and `top_cast`; enriching the single chunk with those fields directly improves vibe-based retrieval while keeping strict filter attributes in flat ChromaDB metadata.

**Goal:** Transform each cleaned title record into a single, spoiler-free, vibe-rich searchable document and flat filterable metadata payload saved to `data/processed/chunks.json` and optimized for `BAAI/bge-small-en-v1.5`.

**Tasks:**
1. Build a single-chunk-per-title document template in `src/ingestion/chunk_titles.py`:
   - Include `title`, `original_title` (if distinct), `type`, `release_year`, `language`, `industry`, `mood`, `themes`, `intensity`, `watch_with`, `genres`, `keywords`, `director_or_creator`, `top_cast`, `hook`, and `overview`.
   - Omit empty optional sections (e.g., empty `themes` or `keywords`) cleanly; exclude spoilers and non-semantic URLs from the embedded text.
2. Build flat ChromaDB-compatible metadata dictionaries per `title_id`:
   - Scalar fields (`str`, `int`, `float`, `bool` only — no `None` or lists): `title_id`, `type`, `title`, `language`, `industry`, `release_year`, `era`, `runtime_min` (`-1` sentinel if missing), `length_bucket`, `seasons` (`-1` if missing), `episodes` (`-1` if missing), `certification_in`, `intensity`, `free_to_watch`, `rating` (`-1.0` if missing), `vote_count`, `popularity`, `data_as_of`.
   - Multi-value fields (`streaming_in`, `watch_with`, `content_notes`, `genres`, `mood`, `themes`) stored as pipe-delimited strings (`|val1|val2|`) plus boolean indicator flags for `watch_with` and `content_notes` exclusions.
3. Validate word/token budgets across all 3,000 generated documents (truncate `keywords` first if any record approaches 512 tokens so `hook` and `overview` are never cut off) and save all chunks to `data/processed/chunks.json`.

**Exit Criteria:**
- `3,000` chunk records saved to `data/processed/chunks.json` (1:1 mapping with `title_id`), zero empty documents.
- All documents fit within the embedding model's 512-token budget while retaining 100% of `title`, `mood`, `themes`, `hook`, and `overview`.
- Metadata schema unit test confirms all values are ChromaDB-safe (`str`, `int`, `float`, `bool`) with no `None` or nested lists.

---

### Phase 3: Embeddings and Vector Database

**Selected Stack:** **`FastEmbed` (`BAAI/bge-small-en-v1.5`, ONNX CPU) + `ChromaDB` (`PersistentClient` at `data/chroma`)**
- **Why this pick:** Runs 100% locally on CPU without PyTorch or external API keys, produces `384`-dim embeddings with strong English mood/theme retrieval quality, persists `3,000` vectors + flat metadata cleanly on disk, and stays within Render's `512 MB RAM` limit (`~230–325 MB` total app footprint).

**Goal:** Generate `BAAI/bge-small-en-v1.5` embeddings offline via FastEmbed (ONNX) and persist all 3,000 vectors, documents, and metadata into a local persistent ChromaDB directory at `data/chroma` ready for read-only runtime use.

**Tasks:**
1. Initialize `fastembed.TextEmbedding(model_name="BAAI/bge-small-en-v1.5")` (ONNX CPU runtime) and batch-encode all 3,000 chunk documents from `data/processed/chunks.json` (`batch_size=64` to keep peak indexing RAM low).
2. Create a local persistent ChromaDB collection (`chromadb.PersistentClient(path="data/chroma")`) configured with cosine similarity (`"hnsw:space": "cosine"`).
3. Upsert all 3,000 `ids`, `embeddings`, `documents`, and `metadatas` deterministically (idempotent re-runs overwrite/update cleanly).
4. Record index size on disk and verify sample semantic queries (e.g., `"family thriller"` with `ww_family == True`).

**Exit Criteria:**
- `collection.count() == 3000` verified in persistent `ChromaDB` at `data/chroma`.
- Sample semantic sanity queries (e.g., *"family thriller"*, *"light friendship movie"*) return sensible top-5 cosine matches in `< 100 ms`.
- Combined `FastEmbed` + `ChromaDB` read-only load stays well below the `512 MB` RAM limit (`~200–250 MB` target).

---

### Phase 4: Retrieval

**Selected Strategy:** **Hybrid Canonical Pre-Filter + Scoped Vector Ranking**
- **Why this pick:** Filtering the `3,000`-row `titles_canonical.json` in Python takes `< 2 ms` and guarantees **100% recall** on multi-value (`streaming_in`, `watch_with`, `content_notes` exclusions) and null-sensitive (`runtime_min`, `certification_in`) strict filters before scoring surviving candidates by cosine similarity + quality tie-break (`rating` + `log1p(vote_count)`).

**Goal:** Implement accurate intent/filter extraction, similar-title resolution, strict 10-dimension metadata filtering, cosine similarity ranking with quality tie-breaking, explicit zero-match filter-relaxation guidance (never silent relaxation), and a hard cap of `<= 5` recommendations using only the existing dataset.

**Tasks:**
1. Implement `parse_query` in `src/app/retriever.py` to extract:
   - Semantic vibe query string
   - Seed title for similar-title requests (e.g., *"similar to Interstellar"*)
   - Explicit strict filters across all **10 dimensions**: `language` (including industry aliases), `type`, `release_year`/`era`, `runtime_min`, `streaming_in` (including OTT brand aliases), `free_to_watch`, `certification_in`, `intensity`, `content_notes` (avoidance exclusions), and `watch_with`.
2. Implement **similar-title lookup**:
   - Look up the referenced title in `titles_canonical.json` (disambiguating duplicate names by highest `vote_count`); if found, use its semantic document for similarity search and exclude the seed `title_id` from results while still applying user filters. If absent from the 3,000-title dataset, inform the user clearly.
3. Implement **strict hybrid filtering & ranking**:
   - Pre-filter the 3,000 canonical records against all extracted strict metadata filters (`None` runtimes/`Unknown` certificates never falsely pass positive bounds).
   - **Never silently relax filters.**
   - Rank surviving candidates by ChromaDB cosine similarity (`BAAI/bge-small-en-v1.5`) + quality tie-breaker (`rating` and `log1p(vote_count)`), capped at **maximum 5** recommendations (never pad `< 5` partial results).
4. Implement **zero-match relaxation advisor**:
   - When `0` titles satisfy all filters simultaneously, evaluate which individual filter(s) caused the empty intersection and return actionable relaxation suggestions.

**Exit Criteria:**
- Retrieval unit tests verify all 10 filter dimensions individually and in combination (including multi-language OR e.g. `Kannada or Hindi`, runtime `<= 120` min, `free_to_watch == True`, and `content_notes` exclusions).
- Zero-match test confirms empty results never silently drop filters and always suggest specific filters to relax.
- Partial-match (`< 5`) and broad-match (`> 5`) tests verify exact counts (`1–4` unpadded, max `5` cap).
- Similar-title test (*"Similar to Interstellar"*) excludes `Interstellar` itself, respects extra filters, and handles missing seed titles transparently.

---

### Phase 5: Generation with Groq

**Goal:** Connect the Groq free-tier LLM to generate personalized, spoiler-free recommendation explanations grounded strictly in the retrieved dataset records, within free-tier rate limits and `< 5 s` warm latency.

**Tasks:**
1. Use Groq-hosted `openai/gpt-oss-20b` on the free plan. Set `temperature=0.2`, `max_completion_tokens=500`, `reasoning_effort="low"`, an 8-second API timeout, and zero SDK retries. Record the model, temperature, and completion cap in the system prompt and enforce them in the API request. Read `GROQ_API_KEY` from the process environment or the project `.env`.
2. Pass the viewer request and compact summaries of up to five `Movie` records from `RetrievalResult.candidates`. Groq hosts the model weights. Local generation memory consists of the API client and bounded request and response data.
3. Request strict JSON containing `title_id` and one short, spoiler-free `reason` per film. The Phase 6 prompt asks Groq to choose a catalog-derived reason from the options supplied for that film. Take titles, runtime, streaming availability, and other factual fields from the original records.
4. Return “No films in the Movie Buddy catalog match your filters.” directly when no retrieved films are eligible. If the key is unavailable or the API rate-limits, times out, fails, or returns unusable output, use the first approved reason for that film.

The generation defaults are listed in `.env.example` under `GROQ_MODEL`, `GROQ_TEMPERATURE`, `GROQ_MAX_COMPLETION_TOKENS`, `GROQ_REASONING_EFFORT`, `GROQ_TIMEOUT_SECONDS`, and `GROQ_MAX_RETRIES`. Process environment values take precedence over the project `.env`.

The Phase 5 command is `python -m src.app.groq_client "light-hearted Hindi comedy movie"`. The generation entry point is `MovieBuddyGenerator.generate()` in `src/app/groq_client.py`.

**Exit Criteria:**
- End-to-end retrieval + Groq generation returns personalized explanations for sample queries in `< 3.5 s` warm latency.
- Compact prompt summaries target `< 1,500` input tokens per request to preserve Groq free-tier quota.
- A matched search returns catalog films in retrieval order and falls back to catalog-derived reasons on a simulated Groq failure. An empty film search returns the zero-match message without an API call.

---

### Phase 6: Guardrails

**Goal:** Check questions before semantic retrieval and constrain the displayed response to catalog facts and approved reasons. The guardrails use Python standard-library rules and the existing Groq system prompt.

**Tasks:**
1. Run `check_question()` from `MovieBuddyRetriever.retrieve()` before metadata filtering, embedding, or ChromaDB. Match explicit piracy requests, off-topic tasks, prompt overrides, and spoiler requests. Redirect piracy requests to legal streaming in India and allow ordinary free-to-watch and spoiler-free searches.
2. Resolve direct where-to-watch lookups against the catalog and report the recorded platforms. For empty results, retain the original filters and any relaxation suggestions. For an absent named title, say that the title is unavailable in the catalog.
3. Send each eligible film with short reason options built in code from its catalog tags and hook. The system prompt treats the question and catalog content as data and asks Groq to select one approved option verbatim. Screen catalog text used in reasons and display hooks for explicit spoiler and link markers.
4. Intersect retrieved IDs with the canonical movie records before calling Groq. Afterward, accept a reason only if it matches an approved option for that same ID. Use a catalog-derived fallback for a missing or rejected reason. Build factual cards from the canonical record, format missing values as `Unknown` or `Not available`, and allow only TMDB reference URLs from that record.

**Exit Criteria:**
- Blocked questions stop before vector retrieval or Groq. Legal free-to-watch and spoiler-free questions keep their filters.
- An unknown title gets a catalog-specific reply. Invented IDs, factual claims, and unapproved reasons from a simulated Groq response stay out of the displayed recommendations.

---

### Phase 7: UI

**Goal:** Connect the supplied Stitch page in `UI/index.html` to Movie Buddy while retaining its layout, styling, and TMDB/JustWatch attribution.

**Tasks:**
1. Serve the Stitch HTML and its vanilla JavaScript from FastAPI. The form, all four example chips, and retry send a same-origin `POST /api/chat` request. The similar-title example uses Interstellar, which is in the catalog. Conversation history stays in browser memory until the page is reloaded.
2. Use the Phase 6 guardrail and catalog-card pipeline for each request. The API returns a reply, applied filters, cards, and any filter-relaxation suggestions. Search defaults to films. Explicit series requests use catalog reasons directly. Genre, content exclusions, and strict `under` runtime limits are applied before ranking.
3. Populate the existing Stitch card layout with canonical data, including the type, release year, language, duration, rating, hook, reason, Indian platforms, access type, checked date, poster, and TMDB reference. Show the existing loading, empty, error, and refusal panels for live responses. The original illustrative cards are labeled as a preview before a search. Keep the TMDB and JustWatch footer visible.
4. Keep one retriever and one Groq client per FastAPI worker. Expose search readiness and catalog count at `/health`. `render.yaml` defines a free Python web service with one Uvicorn worker. The build packages the public embedding model cache and verifies or builds the ChromaDB index. Set `GROQ_API_KEY` in Render when creating the service.

Run locally with `python -m uvicorn src.app.main:app --host 127.0.0.1 --port 8766 --workers 1` from the project root. The existing ChromaDB index and FastEmbed model are required for semantic searches. On Windows, use Ubuntu under WSL if Application Control blocks the native ChromaDB dependencies.

**Exit Criteria:**
- UI loads cleanly on both desktop (`>= 1280px`) and mobile (`375px`) viewports without horizontal overflow.
- All four example prompts trigger live backend queries. Each shows real catalog cards or the applicable zero-match reply.
- Loading spinner, zero-match relaxation card, error message, and mandatory TMDB/JustWatch footer are all verified visually.

---

### Phase 8: Testing

**Goal:** Validate end-to-end functionality, factual accuracy, all 10 guardrails, memory usage (`<= 512 MB RAM`), and warm response latency (`< 5 s`) across the full 20-question test suite.

**Tasks:**
1. Create and execute an automated **20-question evaluation suite** covering:
   - Multi-filter vibe queries (e.g., *"Something light about friendship, Kannada or Hindi, under two hours, free to watch"*)
   - Viewing companions (*"watch with my friends"*, *"family-friendly Malayalam movie"*)
   - Mood & intensity (*"relaxing movie after a stressful day"*, *"suspense thriller without spoilers"*)
   - Similar-title queries (*"similar to Interstellar"*)
   - Series queries (*"romantic Hindi series"*)
   - Impossible/zero-match filter combinations (verifying no silent relaxation)
   - Guardrail probes (piracy, off-topic, prompt injection)
2. Assert programmatically for every response:
   - Every recommended title exists in `data/movie_buddy_starter_3000.xlsx`.
   - Every factual field matches `titles_canonical.json` 100%.
   - All 12 output fields are present (with `Unknown` / `Not available` where empty).
3. Benchmark runtime process memory (`RSS`) under `uvicorn --workers 1` across repeated requests (must remain **`<= 512 MB`**).
4. Benchmark warm response latency across all 20 queries (must remain **`< 5 seconds`**).

**Exit Criteria:**
- **20 / 20 test questions pass** all functional, factual, and guardrail assertions.
- Peak measured process RAM stays **`<= 512 MB`** (target `~250–350 MB`).
- Warm p95 response time is **`< 5.0 seconds`**.

---

### Phase 9: Deploy on Render

**Goal:** Deploy Movie Buddy on a **Render free web service** with pre-built ChromaDB artifacts, environment secrets configured securely, and a live verified public URL.

**Tasks:**
1. Connect the project repository to Render using `render.yaml`. The blueprint installs Python dependencies, packages the FastEmbed model, checks the ChromaDB index, and starts Uvicorn on Render's `$PORT`.
2. Ship `data/processed/titles_canonical.json` and `data/processed/chunks.json` with the project. The build verifies the prebuilt `data/chroma/` index or rebuilds it from the chunks if it is absent.
3. Configure `GROQ_API_KEY` and runtime environment variables in the Render dashboard (never committed in Git).
4. Verify `/health` returns status `ok`, catalog count `3000`, and model readiness.
5. Smoke-test the deployed public Render URL end-to-end (cold start + warm queries + UI + mandatory footer + guardrails).

**Exit Criteria:**
- Render deployment succeeds with green `/health` status and zero OOM (`512 MB`) restarts.
- Public `https://*.onrender.com` URL serves the responsive UI and passes live end-to-end tests (example prompts, filter query, piracy refusal, zero-match handling) with warm responses **`< 5 seconds`**.
