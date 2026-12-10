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
%%{init: {"flowchart": {"nodeSpacing": 24, "rankSpacing": 28, "padding": 10, "wrappingWidth": 230}}}%%
flowchart TB
    subgraph write["Ingest · POST /ingest"]
        direction LR
        feed(["feed/server.py · port 9000<br/>Companies and news pages"])
        intake["app/ingest.py<br/>Fetch, retry, validate"]
        analysis["app/pipeline.py + events.py<br/>Extract facts and quotes<br/>Merge, correct, withdraw"]
        feed --> intake --> analysis
    end

    db[("SQLite · app/db.py<br/>Articles, facts, results, sessions")]

    subgraph read["Serve requests · port 8000"]
        direction LR
        client(["Client or grader"])
        api["app/main.py · FastAPI<br/>GET timeline and sentiment"]
        chat["app/chat.py<br/>Intent, context, delete confirmation"]
        client --> api -->|"POST /chat"| chat
    end

    write -->|"Latest articles + results"| db
    db <-->|"Read results · save sessions"| read

    style write fill:#f2f5f9,stroke:#a7b4ca,color:#263c58
    style read fill:#f2f5f9,stroke:#a7b4ca,color:#263c58
    classDef process fill:#e4efff,stroke:#7197cc,color:#173451
    classDef storage fill:#dcf6e8,stroke:#5b9d78,color:#173c2a
    classDef terminal fill:#f8fafc,stroke:#96a7bd,color:#263c58
    class intake,analysis,api,chat process
    class db storage
    class feed,client terminal
```

Ingest keeps the latest version of each article and filters instruction-like text before extraction. An optional
model can extract facts and falls back to rules if its output fails validation. Chat uses the same results as the
GET routes, cites supporting articles, and rebuilds results after confirmed deletion.

## Tests and evaluation
```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q                    # includes the real local feed and mocked model providers
python evaluation/run_eval.py --rules  # writes evaluation/RESULTS.md
```
`RESULTS.md` lists what still fails. `NOTES.md` has the decisions, the model-use policy, scale limits and cost.
