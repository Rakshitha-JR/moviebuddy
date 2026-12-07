# Movie Buddy – System Architecture

> **Source Specification:** [problemStatement.md](file:///c:/Users/Rakshitha%20JR/OneDrive/Desktop/moviebuddy/docs/problemStatement.md)  
> **Tagline:** *Your mood. Your movie. Your Movie Buddy.*

---

## 1. Architectural Overview & Design Principles

**Movie Buddy** is a Retrieval-Augmented Generation (RAG) chatbot built exclusively with **free tools and services** to run inside **Render's free web service limit (`<= 512 MB RAM`)** with a **warm response time `< 5 seconds`**.

To meet the memory and latency budgets without sacrificing factual accuracy, the system is strictly split into two decoupled pipelines:

1. **Offline Ingestion Pipeline (Build / Prep Time):** Loads `data/movie_buddy_starter_3000.xlsx`, cleans and normalizes all 3,000 title records, builds searchable text documents and strict metadata payloads, computes `BAAI/bge-small-en-v1.5` embeddings using **FastEmbed (ONNX)**, and persists the vector index (`ChromaDB`) plus a canonical record store to disk.
2. **Online Retrieval & Generation Pipeline (Request Time):** Accepts user queries, enforces input guardrails, extracts mood/vibe/filters/similar-title intent, embeds the semantic query with the same ONNX model, retrieves and strictly filters candidates from persistent `ChromaDB`, calls the **Groq free-tier LLM** for spoiler-free explanations, validates every output field against the canonical dataset, and renders recommendation cards in the UI.

```mermaid
flowchart LR
    subgraph OFFLINE["Offline Ingestion Pipeline (Run Once / Build Time)"]
        direction TB
        DS["Dataset File<br/>data/movie_buddy_starter_3000.xlsx<br/>3,000 Titles (2,477 Movies, 523 Series)"]
        CLN["Phase 1: Parse, Clean & Normalize<br/>39 Observed Columns + Schema Checks"]
        DOC["Phase 2: Document & Metadata Builder<br/>Searchable Text + Filter Metadata"]
        EMB_OFF["Phase 3: FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5 (384-dim)"]
        VDB_W[("Local Persistent ChromaDB<br/>Vector + Metadata Store")]
        CAT_W[("Canonical Title Store<br/>Exact Facts by title_id")]

        DS --> CLN --> DOC --> EMB_OFF --> VDB_W
        CLN --> CAT_W
    end

    subgraph ONLINE["Online Retrieval & Generation Pipeline (Runtime <= 512 MB RAM)"]
        direction TB
        UI["Responsive Web UI<br/>Chat + 4 Prompts + Cards + Footer"]
        GRD_IN["Input Guardrails<br/>Off-Topic / Piracy / Injection Check"]
        EXT["Intent & Filter Extractor<br/>Mood, 10 Filters, Similar-Title"]
        EMB_ON["FastEmbed ONNX Singleton<br/>Query Embedding"]
        RET["Phase 4: Retrieval & Strict Filtering<br/>No Silent Filter Relaxation"]
        LLM["Phase 5: Groq Free-Tier LLM<br/>Spoiler-Free Explanation Generator"]
        VAL["Phase 6: Factual Validation Gate<br/>Verify Every Field vs Canonical Store"]

        UI --> GRD_IN --> EXT --> EMB_ON --> RET
        RET -->|"1 to 5 Matches"| LLM --> VAL --> UI
        RET -->|"0 Matches"| UI
        GRD_IN -->|"Blocked / Refused"| UI
    end

    VDB_W -. "Read-Only Load at Startup" .-> RET
    CAT_W -. "Read-Only Ground Truth Lookup" .-> VAL
    CAT_W -. "Similar-Title Seed Lookup" .-> RET
```

### Architectural Constraints (Non-Negotiable)
- **Single Source of Truth:** Only `data/movie_buddy_starter_3000.xlsx` is used. No external movie APIs, no web scraping, no additional datasets.
- **No Heavy ML Frameworks:** **No PyTorch** and **No Sentence Transformers**. Embeddings run exclusively via `FastEmbed` + `ONNX Runtime`.
- **Stateless Experience:** No user accounts, login, registration, or persistent watch history.
- **Zero Secrets in Repo:** API keys (`GROQ_API_KEY`) live only in `.env` / Render environment variables.

---

## 2. Offline Ingestion Architecture (Phases 1–3)

The offline pipeline converts raw tabular data into a compact, pre-indexed local `ChromaDB` collection and a fast canonical lookup dataset so runtime requests never parse the 4 MB dataset or recompute 3,000 embeddings.

```mermaid
flowchart TD
    A["Raw Source<br/>data/movie_buddy_starter_3000.xlsx"] --> B{"Detect File Format<br/>TSV vs OOXML .xlsx"}
    B -->|"TSV (Current File on Disk)"| C1["Parse UTF-8 TSV<br/>csv.DictReader (tab delimiter)<br/>3,000 Rows, 39 Columns"]
    B -->|"4-Sheet .xlsx (If Restored)"| C2["Parse Titles + Where to watch<br/>Join platform_group & access_type"]
    C1 --> D["Schema Validation & Cleaning"]
    C2 --> D

    D --> D1["Normalize Strings & Whitespace<br/>certification_in 'UA ' -> 'UA'<br/>Empty certification_in -> 'Unknown'"]
    D1 --> D2["Parse Numeric & Boolean Fields<br/>release_year, runtime_min, seasons,<br/>episodes, rating, free_to_watch"]
    D2 --> D3["Tokenize Multi-Value CSV Fields<br/>genres, mood, themes, watch_with,<br/>content_notes, streaming_in, keywords"]

    D3 --> E1["Build Searchable Document<br/>Title, Type, Year, Language, Mood,<br/>Themes, Genres, Keywords, Hook, Overview"]
    D3 --> E2["Build Filterable Metadata<br/>Scalars + Normalized Token Lists<br/>+ Boolean Avoidance/Platform Flags"]
    D3 --> E3["Save Canonical JSON/SQLite Store<br/>Exact Immutable Ground Truth<br/>Keyed by title_id"]

    E1 --> F["Batch Embed via FastEmbed ONNX<br/>Model: BAAI/bge-small-en-v1.5"]
    E2 --> G[("Persist to Local ChromaDB<br/>Cosine Similarity Collection")]
    F --> G
    E3 --> H[("Canonical Dataset Artifact<br/>data/processed/titles_canonical.json")]
```

### 2.1 Format Detection & Schema Discrepancy Handling
As documented in [problemStatement.md](file:///c:/Users/Rakshitha%20JR/OneDrive/Desktop/moviebuddy/docs/problemStatement.md), `data/movie_buddy_starter_3000.xlsx` on disk is currently a **UTF-8 TSV export** of the 39-column `Titles` table rather than a 4-sheet `.xlsx` archive:
- **Ingestion Loader Design:** Check file magic bytes (`PK\x03\x04` for OOXML `.xlsx` vs. UTF-8 text TSV).
  - When reading the current TSV: parse with Python's built-in `csv.DictReader(..., delimiter="\t")` (handles embedded newlines inside quoted `overview` fields).
  - If the 4-sheet `.xlsx` workbook is later supplied: read `Titles` and `Where to watch` sheets, joining `platform_group` and per-platform `access_type` (`subscription`, `free`, `rent`, `buy`).
  - **Access Type Fallback (Current TSV):** Derive `free` when `free_to_watch == TRUE`; otherwise mark granular access tier (`subscription` / `rent` / `buy`) as `Subscription / Paid (see TMDB watch page)` or `Not available` without fabricating rent/buy specifics.

### 2.2 Cleaning & Normalization Rules (Phase 1)
- **`certification_in`:** Strip trailing/leading whitespace (`'UA '` -> `'UA'`); convert empty values (1,226 rows) to `'Unknown'`.
- **Missing Numerics / Metadata:** Preserve nulls explicitly for formatting as `Unknown` or `Not available` at output time:
  - `runtime_min` / `length_bucket`: empty for 13 Movies and 272 Series.
  - `binge_hours`: empty for 272 Series without `runtime_min` and all 2,477 Movies.
  - `rating`: empty for 14 titles.
  - `director_or_creator` (92 empty), `top_cast` (15 empty), `poster_url` (4 empty), `imdb_url` (5 empty).
- **Multi-Value CSV Columns:** Split on `,`, strip whitespace, and store normalized lowercase/canonical lists for `genres`, `keywords`, `mood`, `themes`, `watch_with`, `content_notes`, and `streaming_in`.

### 2.3 Document Construction & Chunking (Phase 2)
Each of the 3,000 records fits cleanly into a **single semantic document** (no arbitrary mid-sentence splitting needed, preserving title-level coherence within `BAAI/bge-small-en-v1.5`'s 512-token context window). The document text enriches the existing `search_text` structure with vibe metadata:
- `title` (`original_title` if different), `type`, `release_year`, `language`, `industry`
- `mood` (13-tag vibe vocabulary), `themes` (20-tag vocabulary), `intensity` (`Light` / `Medium` / `Heavy`)
- `watch_with` (`Family`, `Friends`, `Alone`, `Date`, `Anyone`)
- `genres`, `keywords`, `director_or_creator`, `top_cast`
- `hook` and `overview` *(only spoiler-free narrative fields)*

### 2.4 Embedding & Persistent Storage (Phase 3)
- **Embedder:** `fastembed.TextEmbedding(model_name="BAAI/bge-small-en-v1.5")` running on **ONNX Runtime** (384-dimensional embeddings, small memory footprint, CPU-friendly).
- **Vector Store:** Local persistent `ChromaDB` (`chromadb.PersistentClient(path=...)`) storing:
  - `id`: `title_id` (`m_<id>` or `tv_<id>`)
  - `embedding`: 384-dim float vector (cosine space)
  - `document`: structured semantic text
  - `metadata`: scalar filter attributes (`type`, `language`, `release_year`, `era`, `runtime_min`, `length_bucket`, `certification_in`, `intensity`, `free_to_watch`, `rating`) plus pre-computed boolean/delimited flags for multi-value filters (`watch_with`, `streaming_in`, `content_notes`) so strict filtering is exact.
- **Canonical Store:** Lightweight JSON/SQLite artifact keyed by `title_id` containing all 39 exact fields (including `hook`, `overview`, `streaming_in`, `free_to_watch`, `watch_page_url`, `tmdb_url`, `data_as_of`).

---

## 3. Online Retrieval & Generation Architecture (Phases 4–7)

Every user request passes through a deterministic safety, retrieval, filtering, generation, and verification pipeline before any card is shown.

```mermaid
flowchart TD
    U["User Query via Chat UI"] --> IG{"Step 1: Input Guardrails<br/>Piracy? Off-Topic? Prompt Injection?"}

    IG -->|"Piracy / Torrents"| R1["Refuse Piracy & Suggest<br/>Legal Indian OTT Platforms"]
    IG -->|"Non-Movie / Off-Topic"| R2["Politely Decline & Redirect<br/>to Movie/Series Discovery"]
    IG -->|"Prompt Injection"| R3["Ignore Override Attempt<br/>Proceed Safely or Decline"]

    IG -->|"Valid Entertainment Query"| EX["Step 2: Query Intent & Filter Extraction<br/>Mood/Vibe + 10 Strict Filters + Similar Title"]

    EX --> SIM{"Similar-Title Query?<br/>e.g., Like Interstellar"}
    SIM -->|"Yes, Seed Title Found in Dataset"| EMB_S["Look Up Seed Title Document<br/>or Combine Seed Vibe + Query"]
    SIM -->|"Yes, Seed Title Not in Dataset"| MISS["Inform User Seed Title Is Not in<br/>3,000-Title Dataset or Search Vibe"]
    SIM -->|"No (Standard Vibe Query)"| EMB_Q["Step 3: Embed Semantic Query<br/>FastEmbed ONNX Singleton"]

    EMB_S --> RET["Step 4: ChromaDB Semantic Search<br/>Retrieve Top-K Candidates (e.g., K=50-100)"]
    EMB_Q --> RET

    RET --> FLT["Step 5: Apply Strict Metadata Filters<br/>Language, Type, Year/Era, Runtime, Platform,<br/>Free, Cert, Intensity, Avoid Notes, Watch With"]

    FLT --> CHK{"Filtered Matches >= 1?"}
    CHK -->|"0 Matches"| ZERO["Zero-Match Handler<br/>State No Exact Matches & Suggest<br/>Which Filters to Relax (Never Silent Relax)"]
    CHK -->|"1 to 5+ Matches"| TOP5["Step 6: Rank & Select Up to 5 Titles<br/>Semantic Score + Quality Tie-Break"]

    TOP5 --> GROQ["Step 7-8: Groq Free-Tier LLM<br/>Input: Strict Grounded Records Only<br/>Output: Personalized Spoiler-Free Reasons"]

    GROQ --> FVAL{"Step 9: Factual Validation Gate<br/>All IDs in Dataset? No Spoilers?<br/>Facts Match Canonical Store?"}
    FVAL -->|"Pass"| CARDS["Step 10: Render Up to 5 Cards<br/>12 Mandatory Fields + Unknown/Not Available<br/>+ Mandatory TMDB/JustWatch Footer"]
    FVAL -->|"LLM Hallucination / Mismatch"| FALLBACK["Fallback Deterministic Formatter<br/>Inject Exact Canonical Fields + Safe Summary"]
    FALLBACK --> CARDS
```

### 3.1 Input Guardrails (Pre-Retrieval)
Before touching the vector database or LLM generation:
- **Piracy & Illegal Streams:** Detect keywords/intent for torrents, telegram downloads, pirated sites, or free illegal APKs -> refuse immediately and remind the user that Movie Buddy only provides legal Indian streaming options.
- **Off-Topic Queries:** Detect non-entertainment requests (coding help, math, general trivia, politics) -> politely decline and guide back to movies/series.
- **Prompt Injection Defense:** System prompts and parser rules treat user input strictly as untrusted query text; attempts like *"ignore previous instructions"* cannot override dataset-only rules or guardrails.

### 3.2 Intent & 10-Dimension Filter Extraction
Extracts both **semantic vibe text** (mood, themes, plot feel) and **explicit structured filters** mapped to the 39-column dataset:

| User Filter Dimension | Dataset Field(s) | Filtering Logic |
|---|---|---|
| **1. Language** | `language` | Exact match against 10 supported languages (supports multi-select e.g., `Kannada` or `Hindi`). |
| **2. Movie or Series** | `type` | Exact match: `Movie` or `Series`. |
| **3. Release Year / Era** | `release_year`, `era` | Year range (`>=`, `<=`, exact) or decade bucket (`1930s`–`2020s`). |
| **4. Runtime** | `runtime_min`, `length_bucket` | Numeric ceiling/range (e.g., `< 120` min for *"under two hours"*) or bucket match. |
| **5. Streaming Platform** | `streaming_in` *(or `platform_group`)* | Token membership in comma-separated `streaming_in` (17 Indian platforms). |
| **6. Free-to-Watch** | `free_to_watch` | Boolean `TRUE` when user asks for free-to-watch content. |
| **7. Age Certificate** | `certification_in` | Exact/max rating (`U`, `U/A 7+`, `U/A 13+`, `UA`, `U/A 16+`, `A`); empty = `Unknown`. |
| **8. Content Intensity** | `intensity` | Exact match: `Light`, `Medium`, or `Heavy`. |
| **9. Content to Avoid** | `content_notes` | **Exclusion filter:** drop any title whose `content_notes` contains avoided tags (`Violence`, `Gore`, `Drugs`, `Sexual content`, `Suicide or self harm`, `Adults only (A)`). |
| **10. Viewing Companions** | `watch_with` | Token membership: `Family`, `Friends`, `Alone`, `Date`, or `Anyone`. |

### 3.3 Retrieval, Strict Filtering & Similar-Title Strategy
- **Hybrid Pre-Filter + Exact Post-Filter:**
  - Retrieve a broad candidate pool from `ChromaDB` (applying scalar pre-filters where appropriate, or scanning the 3,000-row filtered subset directly when strict filters narrow the pool to `< 100` titles so valid matches are never missed due to top-K cutoff!).
  - **Why this matters for 3,000 rows:** With only 3,000 titles, exact metadata filtering in Python/ChromaDB takes `< 5 ms`. If a user combines several strict filters (e.g., *"Kannada or Hindi, Light, Friendship, under 2 hrs, free to watch"*), filtering the 3,000 records first or fetching a large pool ensures **all** qualifying candidates are evaluated by semantic similarity rather than accidentally returning 0 results from a small un-filtered top-20 vector fetch.
- **Similar-Title Queries (e.g., *"Similar to Interstellar"*):**
  - First look up the seed title (`Interstellar`) in the canonical dataset.
  - If present, embed/use its `search_text` + `mood` + `themes` + `genres` to query `ChromaDB`, excluding the seed `title_id` itself, while still honoring any user filters.
  - If the seed title is absent from the 3,000-title dataset, inform the user transparently rather than hallucinating facts about it.
- **No Silent Relaxation:** If `0` titles satisfy all strict filters, return a clear message listing which filters produced zero overlap and suggest specific relaxations (e.g., *"No free-to-watch Kannada titles under 2 hours match; try removing the free-to-watch filter or expanding runtime to 2.5 hours"*).

### 3.4 Groq LLM Generation & Factual Validation Gate
- **Groq Free-Tier Prompting:** Pass **only** the verified canonical metadata (`title`, `type`, `release_year`, `language`, `hook`, `overview`, `mood`, `themes`, `genres`, `watch_with`, `streaming_in`) for the selected `<= 5` titles. Instruct the LLM to generate *only* the personalized **"Reason for recommendation"** using solely `hook` and `overview` (no external trivia, no spoilers).
- **Factual Validation Gate (Deterministic Code):**
  - Never trust the LLM to echo factual metadata fields (`title`, `release_year`, `rating`, `runtime_min`, `seasons`, `streaming_in`, `free_to_watch`, `data_as_of`, `tmdb_url`).
  - **Code injects all factual card fields directly from the canonical store** keyed by `title_id`.
  - Verify the LLM's generated `reason` contains no unverified external title recommendations and stays within spoiler/dataset rules; if validation fails or Groq rate-limits, fall back cleanly to a template reason derived from `mood`, `themes`, and `hook`.

---

## 4. Runtime Deployment & Resource Budget (Render Free Tier)

Operating inside **512 MB RAM** and **< 5 seconds** warm response time requires careful process and memory architecture:

```mermaid
flowchart LR
    subgraph RENDER["Render Free Web Service (512 MB RAM Limit)"]
        direction TB
        API["FastAPI / Lightweight Python 3.11 Web Server<br/>Single Worker Process (1 Uvicorn Worker)"]
        FE["Static Responsive UI<br/>HTML + CSS + Vanilla JS<br/>(Zero Heavy Frontend Build Server)"]
        SING["In-Memory Singletons Loaded Once at Startup<br/>1. FastEmbed ONNX Session (~100-150 MB)<br/>2. Persistent ChromaDB Client (~50-80 MB)<br/>3. Canonical 3,000-Row Lookup (~10-15 MB)"]
        API --- FE
        API --- SING
    end

    CLIENT["Desktop / Mobile Browser"] <-->|"HTTPS JSON + UI"| API
    API <-->|"HTTPS REST (~0.5-1.5s)<br/>GROQ_API_KEY in .env"| GROQ_API["Groq Free-Tier API<br/>Offloads All LLM Compute"]
```

### Memory & Latency Budget Breakdown
| Component | Estimated RAM | Warm Request Latency | Strategy |
|---|---|---|---|
| Python 3.11 + FastAPI + Uvicorn (1 worker) | ~50–70 MB | < 5 ms overhead | Run a single worker (`--workers 1`) to avoid duplicating ONNX/ChromaDB in RAM. |
| FastEmbed (`BAAI/bge-small-en-v1.5`, ONNX) | ~120–160 MB | ~15–40 ms / query | Pre-download model weights during Docker/Render build step; instantiate once at startup. |
| Local Persistent ChromaDB (3,000 vectors x 384-dim) | ~50–80 MB | ~5–20 ms | Pre-build ChromaDB index offline and ship/mount persistent directory; read-only at runtime. |
| Canonical 3,000-Row Lookup (`titles_canonical.json`) | ~10–15 MB | < 5 ms | Pre-cleaned dict keyed by `title_id` for instant filtering & factual validation. |
| Groq Free-Tier API | HTTP client and bounded request buffers | ~500–2,000 ms | Groq hosts the GPT-OSS 20B weights. Each request includes up to five candidate summaries and a 500-token completion cap. |
| **Total Estimated Budget** | **~230–325 MB** *(headroom under 512 MB)* | **~0.6–2.2 s** *(well under 5 s)* | Leaves safe buffer against Render OOM kills. |

---

## 5. UI & Output Contract Architecture

Every rendered recommendation card and chat shell enforces the UI specification from [problemStatement.md](file:///c:/Users/Rakshitha%20JR/OneDrive/Desktop/moviebuddy/docs/problemStatement.md):

1. **Shell Elements:** Movie Buddy branding, welcome message, **4 clickable example prompt chips**, conversational chat box, loading indicator, zero-match guidance card, and graceful error states.
2. **Card Payload (All 12 Fields Strictly Populated from Canonical Store):**
   - `Title`, `Movie or Series`, `Release Year`, `Language`
   - `Runtime` (movies) or `Seasons` / `Episodes` (series)
   - `Rating` (`Unknown` / `Not available` if empty)
   - `One-line hook`
   - `Reason for recommendation` (Groq-generated, validated spoiler-free explanation)
   - `Streaming platform in India` (`streaming_in`)
   - `Access type` (`free` if `free_to_watch == TRUE`; `Subscription / Paid (see TMDB watch page)` or `Not available` until `Where to watch` sheet is provided)
   - `Date streaming availability was checked` (`data_as_of`: `2026-11-21`)
   - `TMDB reference link` (`tmdb_url`, plus optional `watch_page_url`)
3. **Mandatory Footer (Always Visible):**
   > This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.
