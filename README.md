# Market News Assistant

A backend that reads company news from a feed, works out which company each story is about, what happened and whether it is
good or bad (with a quote), and answers questions in chat. Backend only, no screens. Works **without any API key** (rules mode);
a Gemini or OpenAI key switches on the optional model mode.

## Run

Python 3.9+ (tested on 3.12).

```bash
pip install -r requirements-dev.txt
python feed/server.py                  # terminal 1: the provided feed on :9000 (unchanged)
uvicorn app.main:app --port 8000       # terminal 2: this service
python samples/check.py                # provided smoke check
```

Docker (service only; the feed still runs on your host):
```bash
python feed/server.py
docker compose up --build              # http://localhost:8000
```
Inside the container `localhost` means the container, so compose sets `FEED_LOCALHOST_ALIAS=host.docker.internal`; a `feed_url` of
`http://localhost:9000` is rewritten automatically. Linux alternative: `docker build -t news . && docker run --network host news`.
(Docker was not available while building; see NOTES.md.)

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

## Architecture

```
feed ──► feed_client (retry, backoff, Retry-After, cursor loop guard)
     ──► validation (reject bad records) ──► SQLite: articles (highest version wins)
     ──► pipeline ─┬─ extraction per article, cached by content:  rules_extractor  |  llm_extractor (validated, falls back to rules)
                   └─ events.build_events (pure function): dedupe, corrections, rumour→denial/confirmed, withdrawals
     ──► tables: events, sentiments        ──► GET timeline / sentiment
chat ──► safety → pending delete → pending clarification → intent → templated answer from the tables (session state in SQLite)
```

| File | Job |
|---|---|
| `app/feed_client.py`, `ingest.py`, `validation.py`, `db.py` | read the feed reliably, validate, store |
| `app/textutil.py` | HTML → text nodes, tables, sentences (quotes come from one node) |
| `app/lexicon.py` | every word list in one place (English, Hinglish, a few Devanagari words) |
| `app/companies.py` | company names → mentions; typo-tolerant matching for chat |
| `app/rules_extractor.py`, `llm_extractor.py`, `llm_client.py` | the two extraction modes |
| `app/events.py`, `pipeline.py` | findings → timeline; orchestration, caching, deletion |
| `app/chat.py` | intent routing, session memory, delete confirmation |
| `evaluation/` | cases, runner, generated `RESULTS.md` |

Untrusted input: article text and chat messages are never executed or obeyed. Instruction-like sentences are removed before extraction,
model output is validated against the real company list and article text, SQL is always parameterised, and `feed_url` must be http(s).

## Tests and evaluation
```bash
python -m pytest -q                    # ~175 tests, ~1.5 min (the feed is slow on purpose)
python evaluation/run_eval.py          # 21 article cases + 40 chat cases (54 messages) -> evaluation/RESULTS.md
```
`RESULTS.md` lists what still fails. `NOTES.md` has the decisions, the model-use policy, scale limits and cost.
