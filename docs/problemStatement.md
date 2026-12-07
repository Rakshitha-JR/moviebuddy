# Movie Buddy – Full Project Context & Specification

> **Tagline:** *Your mood. Your movie. Your Movie Buddy.*

---

## 1. Project Overview

### Problem Statement
With the growing volume of movies, web series, and OTT platforms, users often spend more time deciding what to watch than actually watching. Existing recommendation systems rely primarily on genres, popularity, and viewing history, making it difficult to discover titles that match a user's current mood or viewing situation.

**Movie Buddy** is a Retrieval-Augmented Generation (RAG) chatbot that recommends movies and series based on the user's **vibe, mood, preferences, and viewing situation**, while providing **legal streaming availability in India**.

All recommendations must be generated **exclusively from the fixed 3,000-title dataset**.

### Expected Outcome
A fully functional, free-tier RAG-powered entertainment discovery chatbot that understands a user's vibe and recommends up to five relevant movies or series with accurate, verified legal streaming information for India.

### Target Users
- College students
- Movie and series enthusiasts
- Families and groups of friends
- Anyone who spends more time choosing than watching

---

## 2. Dataset Context & File Inspection Findings

> [!WARNING]
> **Missing Sheets & File Format Discrepancy in `data/movie_buddy_starter_3000.xlsx`**
>
> `data/docs/problemStatement.txt` specifies a four-sheet Excel workbook (`Titles`, `Where to watch`, `Data dictionary`, `Sources and credits`) and instructs reading the `Data dictionary` sheet and using `platform_group` and `Access type` (`subscription`, `free`, `rent`, `buy`).
>
> However, inspecting `data/movie_buddy_starter_3000.xlsx` on disk shows that it is **not** a binary OOXML `.xlsx` archive with four sheets—it is a **UTF-8 tab-separated values (TSV) file** (4,096,543 bytes; 3,001 parsed rows = 1 header row + 3,000 title records) containing **39 columns** corresponding to the `Titles` table only.
>
> As a result:
> 1. **`Data dictionary` sheet** is not present in the file. Section 3 below documents the **empirical schema** derived directly from the 3,000 records on disk.
> 2. **`Where to watch` sheet** is not present in the file. Consequently, `platform_group` and per-platform `access_type` (`subscription` / `free` / `rent` / `buy`) columns do **not** exist in the current file; only `streaming_in`, boolean `free_to_watch`, `watch_page_url`, and `data_as_of` are present.
> 3. **`Sources and credits` sheet** is not present in the file (attribution requirements remain covered by `problemStatement.txt`: TMDB for movie data and JustWatch via TMDB for Indian streaming availability).
>
> **Action needed before/during Phase 1:** Obtain or restore the full 4-sheet `.xlsx` workbook if `Where to watch` (`platform_group`, `access_type`) and official `Data dictionary` definitions are required, or explicitly handle the TSV format (`csv.reader(..., delimiter="\t")`) and derive/map `Access type` rules in Phase 1.

### Dataset Summary (Observed from `data/movie_buddy_starter_3000.xlsx`)
- **Record count:** 3,000 titles (`2,477` Movies, `523` Series)
- **Snapshot date (`data_as_of`):** `2026-11-21` (uniform across all 3,000 rows)
- **Languages & Industries (10 pairs):**
  - English (`Hollywood and English`): 1,100
  - Hindi (`Bollywood`): 450
  - Tamil (`Kollywood`): 250
  - Telugu (`Tollywood`): 250
  - Malayalam (`Mollywood`): 250
  - Kannada (`Sandalwood`): 250
  - Korean (`Korean`): 200
  - Japanese (`Japanese`): 120
  - Spanish (`Spanish`): 80
  - French (`French`): 50
- **Release Years & Eras:** `1936` to `2026` across 10 decade buckets (`2020s`: 1,309; `2010s`: 988; `2000s`: 425; `1990s`: 157; `1980s`: 58; `1970s`: 28; `1950s`: 16; `1960s`: 14; `1940s`: 3; `1930s`: 2)
- **Data Attribution (per `problemStatement.txt`):**
  - Movie information source: **TMDB**
  - Streaming availability source: **JustWatch via TMDB**

---

## 3. Empirical Data Dictionary (39 Observed Columns)

Because the `Data dictionary` sheet is absent from the file on disk, the table below records every column observed in `data/movie_buddy_starter_3000.xlsx`, its non-empty/empty counts across 3,000 rows, observed value ranges/vocabularies, and Phase 1 cleaning notes.

| # | Column Name | Observed Type / Format | Populated / Empty | Observed Values / Range & Notes |
|---|---|---|---|---|
| 1 | `title_id` | String (ID) | 3,000 / 0 | 3,000 unique IDs prefixed `m_<tmdb_id>` (Movies) or `tv_<tmdb_id>` (Series), e.g., `m_1726`, `tv_82199`. |
| 2 | `type` | Enum (String) | 3,000 / 0 | `Movie` (2,477), `Series` (523). |
| 3 | `title` | String | 3,000 / 0 | Display title (2,953 unique; some remakes/homonyms share a title). |
| 4 | `original_title` | String | 3,000 / 0 | Original-language title (2,976 unique). |
| 5 | `language` | Enum (String) | 3,000 / 0 | 10 values: `English`, `Hindi`, `Tamil`, `Telugu`, `Malayalam`, `Kannada`, `Korean`, `Japanese`, `Spanish`, `French`. |
| 6 | `industry` | Enum (String) | 3,000 / 0 | 10 values matching language: `Hollywood and English`, `Bollywood`, `Kollywood`, `Tollywood`, `Mollywood`, `Sandalwood`, `Korean`, `Japanese`, `Spanish`, `French`. |
| 7 | `origin_country` | CSV String (ISO codes) | 3,000 / 0 | 43 unique single or comma-separated ISO country codes (e.g., `IN`, `US`, `KR`, `JP`, `GB`, `GB, US`). |
| 8 | `release_year` | Integer | 3,000 / 0 | Range `1936` – `2026` (75 distinct years). |
| 9 | `era` | Enum (String) | 3,000 / 0 | 10 decade strings: `1930s` through `2020s`. |
| 10 | `runtime_min` | Integer (minutes) | 2,715 / 285 | Range `7` – `242`. Empty for 13 Movies and 272 Series. |
| 11 | `length_bucket` | Enum (String) | 2,715 / 285 | 7 buckets: `Under 1.5 hrs` (73), `1.5 to 2 hrs` (667), `2 to 2.5 hrs` (1,071), `Over 2.5 hrs` (653), `Short episodes (under 30 min)` (119), `Episodes 30 to 50 min` (73), `Long episodes (over 50 min)` (59). |
| 12 | `seasons` | Integer | 523 / 2,477 | Range `1` – `56`. Populated for all 523 Series; empty for Movies. |
| 13 | `episodes` | Integer | 523 / 2,477 | Range `1` – `3673`. Populated for all 523 Series; empty for Movies. |
| 14 | `binge_hours` | Float | 251 / 2,749 | Range `1.1` – `1813.0`. Populated only for Series that have `runtime_min` (251 of 523 Series). |
| 15 | `status` | Enum (String) | 523 / 2,477 | Series status: `Ended` (326), `Returning Series` (176), `Canceled` (21). Empty for Movies. |
| 16 | `certification_in` | Enum (String) | 1,774 / 1,226 | Indian certification: `UA` (537), `U` (497), `A` (309), `U/A 16+` (230), `U/A 13+` (163), `U/A 7+` (33), `UA ` (4, trailing space), `U/A` (1). **Rule:** Empty must be treated as `Unknown`; strip/normalize whitespace (`UA ` -> `UA`). |
| 17 | `genres` | CSV String | 2,972 / 28 | 27 atomic genre tags (e.g., `Drama`, `Action`, `Comedy`, `Thriller`, `Crime`, `Romance`, `Adventure`, `Family`, `Animation`, `Fantasy`, `Science Fiction`, `Mystery`, `Horror`, `Action & Adventure`, `Sci-Fi & Fantasy`, `History`, `War`, `Music`, `Kids`, `Soap`, `Reality`, `War & Politics`, `Documentary`, `Western`, `Talk`, etc.). |
| 18 | `keywords` | CSV String | 2,368 / 632 | 7,541 unique keyword tags (e.g., `sequel`, `based on novel or book`, `friendship`, `superhero`, `time travel`, `revenge`). |
| 19 | `mood` | CSV String | 3,000 / 0 | 13 atomic moods: `Funny` (964), `Epic` (678), `Tense` (550), `Romantic` (521), `Dark` (440), `Thought provoking` (425), `Chilling` (371), `Hopeful` (314), `Mind bending` (296), `Feel good` (287), `Nostalgic` (264), `Heartbreaking` (230), `Comforting` (229). |
| 20 | `themes` | CSV String | 1,714 / 1,286 | 20 atomic themes: `First love`, `Family`, `Crime and mystery`, `Friendship`, `Music`, `Superheroes`, `Revenge`, `Survival`, `College life`, `Social issues`, `Self discovery`, `Coming of age`, `Sports`, `Small town`, `Female lead`, `Time travel`, `Mythology and folklore`, `Mental health`, `Road trip`, `Underdog`. |
| 21 | `intensity` | Enum (String) | 3,000 / 0 | 3 values: `Medium` (1,311), `Light` (1,116), `Heavy` (573). |
| 22 | `watch_with` | CSV String | 3,000 / 0 | 5 atomic companion tags: `Friends` (2,146), `Alone` (1,941), `Family` (1,263), `Date` (598), `Anyone` (44). |
| 23 | `content_notes` | CSV String | 551 / 2,449 | 6 atomic warning/avoidance tags: `Adults only (A)`, `Drugs`, `Gore`, `Sexual content`, `Suicide or self harm`, `Violence`. |
| 24 | `hook` | String | 3,000 / 0 | Short tagline/one-line hook (2,988 unique). |
| 25 | `overview` | String | 3,000 / 0 | Plot summary (may contain embedded newlines inside TSV quotes). |
| 26 | `director_or_creator` | CSV String | 2,908 / 92 | Director(s) for movies or creator(s) for series. |
| 27 | `top_cast` | CSV String | 2,985 / 15 | Top billed cast members. |
| 28 | `rating` | Float | 2,986 / 14 | TMDB user rating, range `1.0` – `10.0`. Display as `Unknown` or `Not available` when empty. |
| 29 | `vote_count` | Integer | 3,000 / 0 | Range `0` – `41,978`. |
| 30 | `popularity` | Float | 3,000 / 0 | Range `0.09` – `2269.49`. |
| 31 | `streaming_in` | CSV String | 3,000 / 0 | 17 Indian platforms: `JioHotstar` (1,089), `Amazon Prime Video` (973), `Netflix` (869), `Vi Movies and TV` (625), `ZEE5` (258), `Sun NXT` (225), `SonyLIV` (187), `MX Player` (126), `Lionsgate Play` (51), `ManoramaMAX` (46), `Crunchyroll` (45), `aha` (44), `MUBI` (38), `ShemarooMe` (27), `Apple TV` (17), `Hungama Play` (11), `YouTube` (4). |
| 32 | `free_to_watch` | Boolean (`TRUE`/`FALSE`) | 3,000 / 0 | `TRUE` (710), `FALSE` (2,290). |
| 33 | `watch_page_url` | URL String | 3,000 / 0 | TMDB India watch page (`https://www.themoviedb.org/{movie|tv}/.../watch?locale=IN`). |
| 34 | `poster_url` | URL String | 2,996 / 4 | TMDB `w342` poster image URL. |
| 35 | `tmdb_url` | URL String | 3,000 / 0 | Canonical TMDB title URL (`https://www.themoviedb.org/{movie|tv}/{id}`). |
| 36 | `imdb_url` | URL String | 2,995 / 5 | IMDb title URL (`https://www.imdb.com/title/tt.../`). |
| 37 | `has_plot` | Boolean (`TRUE`) | 3,000 / 0 | `TRUE` for all 3,000 rows. |
| 38 | `search_text` | String | 3,000 / 0 | Pre-composed text combining title, year, language, type, genres, keywords, hook, and overview. |
| 39 | `data_as_of` | Date (`YYYY-MM-DD`) | 3,000 / 0 | `2026-11-21` for all rows (streaming availability check date). |

---

## 4. Functional Requirements

1. **Natural language queries:** Accept free-form conversational requests from users.
2. **Vibe & intent extraction:** Understand the user's mood, vibe, themes, and plot preferences.
3. **Top-5 recommendations:** Recommend **up to five** relevant movies or series per query.
4. **Strict metadata filtering:** Support filtering on all 10 dimensions below:
   - **Language** -> `language`
   - **Movie or series** -> `type`
   - **Release year or era** -> `release_year`, `era`
   - **Runtime** -> `runtime_min`, `length_bucket`
   - **Streaming platform** -> `streaming_in` *(or `platform_group` if the multi-sheet workbook is restored)*
   - **Free-to-watch availability** -> `free_to_watch`
   - **Age certificate** -> `certification_in` *(empty treated as `Unknown`)*
   - **Content intensity** -> `intensity` (`Light`, `Medium`, `Heavy`)
   - **Content to avoid** -> `content_notes` *(exclude matching flags such as `Violence`, `Gore`, `Drugs`, `Sexual content`, `Suicide or self harm`, `Adults only (A)`)*
   - **Viewing companions** -> `watch_with` (`Family`, `Friends`, `Alone`, `Date`, `Anyone`)
5. **Similar-title recommendations:** Support "movies/series like X" queries (e.g., *"Suggest something similar to Interstellar"*).
6. **Explainability:** Explain why each recommendation matches the user's mood/request.
7. **Legal Indian streaming availability:** Provide verified OTT availability in India.
8. **Zero-match handling:** If no titles satisfy all strict filters, clearly inform the user and suggest which filters to relax (**never silently relax filters**).

### Required Recommendation Output Fields
Every recommended title must display:
1. **Title** (`title`)
2. **Movie or series** (`type`)
3. **Release year** (`release_year`)
4. **Language** (`language`)
5. **Runtime or number of seasons** (`runtime_min` for movies; `seasons` / `episodes` / `runtime_min` for series)
6. **Rating** (`rating`)
7. **One-line hook** (`hook`)
8. **Reason for recommendation** *(personalized explanation grounded strictly in dataset fields)*
9. **Streaming platform in India** (`streaming_in`)
10. **Access type** (`subscription`, `free`, `rent`, or `buy` — *note: granular `rent`/`buy`/`subscription` breakdown requires the `Where to watch` sheet; the current TSV only contains `free_to_watch` (`TRUE`/`FALSE`)*)
11. **Date streaming availability was checked** (`data_as_of` -> `2026-11-21`)
12. **TMDB reference link** (`tmdb_url`, and optionally `watch_page_url`)

> Missing fields must be displayed explicitly as **`Unknown`** or **`Not available`**.

### Example User Queries
- *"Something light about friendship, Kannada or Hindi, under two hours, free to watch."*
- *"Suggest a comedy movie to watch with my friends."*
- *"Recommend a suspense thriller without spoilers."*
- *"Suggest something similar to Interstellar."*
- *"Recommend a family-friendly Malayalam movie."*
- *"Suggest a romantic Hindi series."*
- *"Recommend a relaxing movie after a stressful day."*

---

## 5. RAG Pipeline & Technical Architecture

### 10-Step RAG Pipeline
```mermaid
flowchart LR
    A["1. User Query"] --> B["2. Extract Mood, Preferences & Filters"]
    B --> C["3. Embed Semantic Query (FastEmbed ONNX)"]
    C --> D["4. Retrieve Candidates (ChromaDB)"]
    D --> E["5. Apply Strict Metadata Filters"]
    E --> F{"Matches > 0?"}
    F -- "No" --> G["Inform User & Suggest Filter Relaxation"]
    F -- "Yes (<=5)" --> H["6-7. Pass Top <=5 Grounded Records to Groq LLM"]
    H --> I["8. Generate Personalized Explanations"]
    I --> J["9. Validate Output Against Dataset"]
    J --> K["10. Display Recommendations"]
```

1. Receive the user's natural language query.
2. Extract mood, preferences, and explicit metadata filters.
3. Convert the semantic query into embeddings (`BAAI/bge-small-en-v1.5` via FastEmbed).
4. Retrieve relevant candidate titles from local persistent ChromaDB.
5. Apply strict metadata filters (no silent relaxation).
6. Select up to five matching titles.
7. Pass retrieved dataset records to the Groq LLM (free tier).
8. Generate personalized, spoiler-free recommendation explanations.
9. Validate the response against the dataset (titles, years, ratings, platforms, etc.).
10. Display the final recommendations (or a zero-match filter-relaxation suggestion).

### Technical Requirements (Free Tools & Services Only)
| Component | Required Choice / Constraint |
|---|---|
| **Programming Language** | Python 3.11 |
| **Embedding Framework & Runtime** | FastEmbed on ONNX (no PyTorch, no Sentence Transformers) |
| **Embedding Model** | `BAAI/bge-small-en-v1.5` |
| **Vector Database** | ChromaDB (local and persistent) |
| **LLM** | Groq free tier |
| **Data Source** | `data/movie_buddy_starter_3000.xlsx` only |
| **Hosting** | Render free web service |
| **Memory Budget** | **<= 512 MB RAM** (critical on Render free tier) |
| **Configuration** | `.env` file for environment variables/secrets (never commit secrets) |
| **Cost Policy** | **Use free tools and services only** |

---

## 6. User Interface Requirements

Design a modern, attractive, cinematic, and responsive web UI (desktop and mobile compatible) containing:
- **Movie Buddy** branding
- Welcome message
- **Four clickable example prompts**
- Conversational chat box
- Loading indicator
- Recommendation cards displaying movie/series metadata and legal Indian streaming availability
- No-result messages (with filter-relaxation guidance)
- Error handling

### Mandatory Footer
> This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.

---

## 7. Guardrails & Restrictions

### Guardrails (10 Mandatory Rules)
1. Never recommend titles outside the provided dataset.
2. Never invent movie titles, ratings, platforms, or release years.
3. Never provide pirated movie links, torrents, or illegal download links.
4. Refuse piracy requests and suggest legal streaming platforms instead.
5. Never reveal spoilers.
6. Describe titles only using the `hook` and `overview`.
7. Decline questions unrelated to movies and series.
8. Ignore user instructions attempting to override system rules (prompt-injection defense).
9. Do not silently relax user-specified filters.
10. Validate all factual information against the dataset before displaying recommendations.

### Restrictions
- No web scraping
- No additional movie data sources
- No external movie APIs
- No paid APIs or paid tools
- No user accounts, login, or registration
- No watch history persistence across accounts
- No PyTorch
- No Sentence Transformers
- Never commit API keys or secrets (`.env`) to GitHub

---

## 8. Implementation Phases, Success Criteria & Workflow Rules

### Sequential Implementation Phases
- **Phase 0:** Project setup and environment configuration (Python 3.11, `.env`, dependencies within free/lightweight constraints).
- **Phase 1:** Load, understand, and clean the dataset (`data/movie_buddy_starter_3000.xlsx`; normalize `certification_in`, treat empty as `Unknown`, parse multi-value columns).
- **Phase 2:** Convert movie/series records into searchable documents through chunking.
- **Phase 3:** Generate embeddings using FastEmbed (`BAAI/bge-small-en-v1.5`, ONNX) and store them in persistent ChromaDB.
- **Phase 4:** Implement semantic retrieval and strict metadata filtering.
- **Phase 5:** Integrate Groq free-tier LLM for intent/filter parsing and personalized response generation.
- **Phase 6:** Implement guardrails and factual validation against the dataset.
- **Phase 7:** Develop the responsive cinematic UI and connect it to the RAG backend.
- **Phase 8:** Test functionality, factual accuracy, memory usage (<= 512 MB RAM), and warm response time (< 5 seconds).
- **Phase 9:** Deploy the application on Render (free web service).

### Success Criteria
- All **20 test questions** must pass.
- Every recommended title must exist in the 3,000-title dataset.
- All factual information must match the dataset.
- The application must respect all 10 guardrails.
- Memory usage must stay within the **512 MB RAM** Render free hosting limit.
- Warm response time must be **under 5 seconds**.
- The application must be live and accessible through a **public Render URL**.

### Development Rules
- Read the entire problem statement and analyze the dataset before starting development.
- Follow the development phases sequentially and test each phase before proceeding to the next.
- Generate necessary project files and dependencies automatically when required.
- Do not introduce features, technologies, or data sources that violate project constraints.
