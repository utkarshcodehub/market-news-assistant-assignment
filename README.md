# Market News Assistant

A backend that reads company news from a feed, works out which company each story is about, what happened and whether it is
good or bad (with a quote), and answers questions in chat. Backend only, no screens. Works **without any API key** (rules mode);
a Gemini or OpenAI key switches on the optional model mode.

## Run locally

Both options start the API at `http://localhost:8000` and the supplied feed at `http://localhost:9000`. Both work without a model API key.

### Without Docker

Install Python 3.11, then run these commands from the repository root. On Windows, make sure the installer adds Python to your PATH.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

**macOS and Linux**

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run.py
```

Run the last command each time you want to start the API and feed. Press Ctrl+C to stop both.

### With Docker

With Docker Compose installed, run this from the repository root.

```bash
docker compose up --build
```

Compose uses the unchanged feed server and stores SQLite data in a named volume. The API maps the starter's
`http://localhost:9000` URL to the feed container. Both published ports bind to loopback.

Check the containerized API from a second terminal while Compose is running.

```bash
docker compose exec api python samples/check.py
```

### Check the API without Docker

In a second terminal, run `.\.venv\Scripts\python.exe -X utf8 samples\check.py` on Windows or
`.venv/bin/python -X utf8 samples/check.py` on macOS and Linux. The official check resets the running database
before ingesting the sample feed.

### Model mode (optional)
```bash
export GEMINI_API_KEY=...     # or OPENAI_API_KEY=...   (never commit keys)
```
| Variable | Default | Meaning |
|---|---|---|
| `EXTRACTOR` | `auto` | `auto` = model if a key exists, else rules; `rules` forces rules |
| `GEMINI_MODEL` / `OPENAI_MODEL` | `gemini-2.5-flash` / `gpt-4o-mini` | change if a name is retired |
| `LLM_BUDGET_SECONDS` | 75 | after this, remaining articles use rules for this ingest |
| `LLM_CHAT_ENABLED` | 1 | let the model classify chat messages the rules cannot |
| `FEED_API_KEY` | `demo-key` | header sent to the feed |
| `DB_PATH` | `market_news.db` | SQLite file |

`GET /health` (extra, not in the contract) shows the active mode and model token counters.

## API
`POST /reset`, `POST /ingest {"feed_url": "http://localhost:9000"}`, `GET /companies/{ticker}/timeline`,
`GET /companies/{ticker}/sentiment`, `POST /chat {"session_id": "...", "message": "..."}`. Formats: `API_CONTRACT.md`.

## Bonus real news search

`GET /bonus/news?query=Toyota&limit=3` searches the last seven days of coverage through
[GDELT DOC 2.0](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/). It needs internet access and no key.
The response gives source links, titles, domains, languages, and the times GDELT saw them. Real news lookups
leave the assignment feed data untouched. The endpoint returns 429 with `Retry-After` for rate limits and
502 for an unavailable or unusable upstream response.

## Architecture

```mermaid
flowchart TD
    subgraph ingest["Ingest news · POST /ingest"]
        feed["Supplied feed · port 9000"] --> fetch["Fetch companies and article pages<br/>Retry temporary failures"]
        fetch --> validate["Validate articles<br/>Collect rejected IDs"]
        validate --> articles[("SQLite · companies and articles<br/>Keep the highest article version")]
        articles --> extract["Extract company, event, sentiment, and quote<br/>Rules mode or optional model with rules fallback"]
        extract --> facts[("SQLite · cached article facts")]
        facts --> rebuild["Rebuild timelines and sentiment<br/>Merge reports, apply corrections, exclude withdrawals"]
        rebuild --> results[("SQLite · events and sentiment")]
    end

    subgraph serve["Answer requests · FastAPI on port 8000"]
        endpoints["GET timeline and sentiment"] -->|"Read by ticker"| results
        chat["POST /chat"] --> route["Resolve intent and company<br/>Clarify ambiguity or confirm deletion"]
        route <-->|"Remember context and pending actions"| sessions[("SQLite · chat sessions")]
        route -->|"Read supporting evidence"| results
    end
```

**Ingest** extracts article facts and reuses them when the article content, company directory, and extraction settings match.
**Chat** reads the same results as the direct endpoints and formats replies with supporting article IDs. A confirmed
deletion rebuilds the result tables while preserving evidence shared with other companies. The bonus GDELT
lookup runs independently of the assignment feed.

| File | Job |
|---|---|
| `app/feed_client.py`, `ingest.py`, `validation.py`, `db.py` | read the feed reliably, validate, store |
| `app/textutil.py` | HTML → text nodes, tables, sentences (quotes come from one node) |
| `app/lexicon.py` | every word list in one place (English, Hinglish, a few Devanagari words) |
| `app/companies.py` | company names → mentions; typo-tolerant matching for chat |
| `app/rules_extractor.py`, `llm_extractor.py`, `llm_client.py` | the two extraction modes |
| `app/events.py`, `pipeline.py` | findings → timeline; orchestration, caching, deletion |
| `app/chat.py` | intent routing, session memory, delete confirmation |
| `app/real_news.py` | optional GDELT lookup and response validation |
| `evaluation/` | cases, runner, generated `RESULTS.md` |

Untrusted input: article text and chat messages are never executed or obeyed. Instruction-like sentences are removed before extraction,
model output is validated against the real company list and article text, SQL is always parameterised, and `feed_url` must be http(s).

## Tests and evaluation
```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q                    # includes the real local feed and mocked model providers
python evaluation/run_eval.py --rules  # writes evaluation/RESULTS.md
```
`RESULTS.md` lists what still fails. `NOTES.md` has the decisions, the model-use policy, scale limits and cost.
