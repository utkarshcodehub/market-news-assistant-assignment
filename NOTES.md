# NOTES

Everything below describes what is in this repository. Numbers marked *measured* were measured on the sample feed;
numbers marked *estimated* were not (they need a model key and I did not run one against a live model API; see "Honest gaps").

## 1. Three decisions, and what I rejected

### Decision 1: events are *recomputed* from stored articles, never patched in place
Articles are stored (highest version wins). Per-article facts are cached. Events and sentiment are rebuilt by one pure function
(`app/events.py`) that reads the currently valid articles oldest-first.
Withdrawal, deletion, re-ingest, newer versions and out-of-order arrival all become "run it again", so they cannot drift out of sync.
- *Rejected: updating events as each article arrives.* A withdrawal or a version change would need undo logic for every merge.
- *Rejected: "group by company + event type" as the merge rule.* Two different results announcements (n001, n022) would merge.
  Type and company are only used to find the *target* of a correction or denial. A plain article joins an event only if it is the same story
  (same type and same figure within 30 days, or no figure and within 3 days, or very similar wording within 14 days).
- *Rejected: deduplicating by text hash only.* It catches "(Syndicated)" copies but not a re-written copy of the same recall.

### Decision 2: two extraction modes behind one interface, with the model fenced in
Rules mode is complete on its own (no key, no network, deterministic, ~1 ms per article). Model mode (Gemini or OpenAI) produces the
same finding shape, and every answer is checked before it is trusted: fixed enums, real tickers only, the company must actually be named
in the article, the quote must be an exact substring of one paragraph (repaired from the real text or rejected), and injected sentences are
removed *before* the model sees the article. Any failure falls back to rules for that article, flagged `degraded` so the next run retries the model.
- *Rejected: model only.* The service must start and answer without a key.
- *Rejected: rules only.* Rules hit a ceiling on Hinglish, rival-company sentences, multi-event articles and unusual phrasing (see `evaluation/RESULTS.md`).
- *Rejected: trusting model output.* A model can be talked into tagging a company the article never mentions; grounding catches that (`tests/test_llm.py`).
- *Rejected: letting the model write chat replies.* Replies are templates filled from stored data, so they cannot invent facts.

### Decision 3: chat is a deterministic state machine; the model only classifies messages the rules cannot
Order of checks: safety (advice / unsafe) → pending delete → pending clarification → intent. Deletion needs a strict "yes" (every word of the reply
must be a confirmation word), anything else clears the pending deletion and is treated as a new message, and the model is not allowed to choose `delete`
(`test_model_can_never_trigger_a_delete_through_chat`). Session state (last company, pending delete, pending clarification) is stored in SQLite per `session_id`.
- *Rejected: an LLM agent with tools.* It would make deletion depend on model judgement.
- *Rejected: loose yes-matching* ("starts with do/go/ok"). My own first version treated "delete everything" as a confirmation word (a bug found while stress-testing
  chat), and with a deletion pending it would have accepted "do you know about Kovrin" as a yes. Strictness is the fix.

Smaller choices: quotes only ever come from a single text node (guaranteed substring however the grader cleans HTML); company mentions are attributed
sentence by sentence (n015); a company named after "rival/beating/versus" is not the sentence's subject; a deleted company stays deleted across re-ingest until `/reset`;
event date is the date as written in `published_at` (no UTC conversion); `value` is `null` for percentage-only figures.

## 2. When a model is used, and when it is not

| Step | Rules | Model (only if a key is set) |
|---|---|---|
| Feed reading, validation, versions, dedupe, correction/denial logic, deletion | always | never |
| Company tagging, event type, value, stance, sentiment, quote | default | optional replacement, validated, per-article fallback to rules |
| Injection removal | always, before any model sees text | n/a |
| Chat safety checks (advice, unsafe, mass delete) | always, first | never |
| Chat intent and company | rules, typo-tolerant, Hinglish | only for messages rules cannot classify; output limited to 5 intents and known tickers |
| Chat reply text, delete decision | templates / state machine | never |

## 3. One case where an AI tool was wrong
Two mistakes from an AI-assisted draft were caught during review and testing:
1. **A test that could never fail.** The first "ingesting twice changes nothing" test compared the database with *itself*
   (`articles() == {... for k, v in articles().items()}`), so it passed even if re-ingest corrupted data. I only noticed on review.
   It was replaced by a before/after snapshot comparison, and I later mutation-tested the new suites (break the code on purpose, confirm a test fails).
2. **A currency regex that read "covers" as "Rs".** The pattern `rs\.?` had no word boundary, so "recall covers 21,000 units" was parsed as a money
   amount and the recall value was dropped. It was found by running the extractor over the sample articles (n008), then fixed and covered by a test.

## 4. What breaks at 1 lakh (100,000) articles

| Area | Problem at 100k | Fix |
|---|---|---|
| Fetching | 6 records/page, 4 requests per 2 s => ~16,700 pages => **at least ~2.3 hours** per full crawl, single stream | resume from a stored cursor / "since" filter; ingest only new pages |
| Rebuild | `pipeline.run` reloads every valid article's facts and rebuilds all events on every ingest (O(N)) | mark affected tickers dirty and rebuild only those |
| Dedupe | scans a company's events linearly per article (quadratic for busy companies) | index events by (type, value); MinHash for near-duplicate text |
| Company matching | one regex per name per sentence (O(companies x sentences)) | single-pass Aho-Corasick over all names |
| Chat fuzzy match | difflib over a token table per message | trigram index |
| Model cost | ~59M input + ~15M output tokens for one full pass (*estimated*, ~590 in / ~150 out per article) and ~10 h wall time at 4 workers x ~1.5 s | cache (already keyed by content), batch API, rules triage so only hard articles go to the model |
| Storage | SQLite has one writer; WAL helps readers only | Postgres; partition `articles` by date |
| Sessions | table grows without limit | TTL cleanup |

## 5. Cost and response time per message

Chat (*measured*, 50 messages, sample data, rules mode): median 3.2 ms, p95 4.1 ms over HTTP (1.3 ms median in-process). Cost: none.
No model call is made unless the rules cannot classify the message and a key exists. Such a call is ~300 tokens in / ~30 out (*estimated*), plus network latency I did not measure.

Ingest (*measured*): the sample feed takes ~11 s end to end, almost all of it the feed's own faults (4 retries, 2 rate limits, one 8 s page).
Rules extraction of 21 articles took 16 ms. In model mode the same 21 articles are ~12k tokens in, ~3k out (*estimated*); multiply by your provider's current price
(I did not hard-code prices; `GET /health` reports real token counters once a key is used).

## 6. Honest gaps
- **The model path has not been run against a live Gemini/OpenAI API.** It is tested against a local mock of both HTTP APIs (bad JSON, bad enums, invented tickers,
  altered quotes, 429/500, slow answers, injection attempts). Please run `python evaluation/run_eval.py` once with a real key and read the model-mode results.
  Model names are configurable (`GEMINI_MODEL`, `OPENAI_MODEL`) because names change.
- **Docker was not built here** (no Docker available). The compose file parses and the exact install/start steps were run in a clean virtual environment.
- One event per company per article (the Hinglish two-event article A16 fails). Rules mode cannot catch paraphrased injections with no trigger words (A21).
  A rival named in a *separate* sentence still gets that sentence's content. Hindi-script coverage is a handful of words.
- Percentage-only results have `value: null`; the table fallback takes the *last* row's figure, which is a guess for multi-quarter tables.
- The optional real-news-API bonus was not attempted.
