# Market News Assistant

A backend that reads company news from a feed, works out which company each story is about, what happened and whether it is
good or bad (with a quote), and answers questions in chat. Backend only, no screens. Works **without any API key** (rules mode);
a Gemini or OpenAI key switches on the optional model mode.

## Run

Start the API on port 8000 and the supplied feed on port 9000 with Docker Compose:

```bash
docker compose up --build
```

Compose uses the unchanged feed server and stores SQLite data in a named volume. The API maps the starter's
`http://localhost:9000` URL to the feed container. Both published ports bind to loopback.

For native startup with Python 3.11, install the dependencies once with `python -m pip install -r requirements.txt`,
then run `python run.py`. It starts both processes in UTF-8 mode. Stop them with Ctrl+C.

In a second terminal, run `python samples/check.py`. The official check resets the running database before ingesting the sample feed.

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
