# Notes

Verification uses the official feed, additional test cases, and local mocks of Gemini and OpenAI.

## Three decisions

### Rebuild events from the evidence

SQLite keeps the highest version of each article and caches extracted facts. Rebuild timelines and sentiment from the current articles so withdrawals, updates, and deletion all use the same logic. A correction replaces the event value while retaining the previous figure as evidence that can match late copies.

**Rejected alternatives.** Patching each stored event in place requires undo logic for every withdrawal. Grouping by company, event type, and figure can merge two independent recalls with the same count. A text hash alone misses syndicated stories with different wording.

### Make model use optional

Rules mode extracts facts and answers chat without calling a model. If configured, a model can extract facts from an article or classify a chat message that the rules could not classify. Its output is checked against the allowed values, known companies, and article evidence. Invalid or unavailable model responses fall back to rules. Feed handling, event matching, and answer rendering stay deterministic.

**Rejected alternatives.** Model-only extraction makes the required keyless startup unusable. Passing through an unvalidated model answer can attach made-up figures, tickers, or quotations. Template replies show precisely which stored evidence was used.

### Confirm destructive chat requests in code

Resolve one company before asking for confirmation. The confirmation must be an explicit affirmative such as “yes” or “haan” in the same session. Another request clears the pending action. Shared evidence remains available to other companies.

**Rejected alternatives.** A model with database actions would put deletion under model control. Loose matching would allow replies such as “go ahead” to confirm an action when the service asked for an explicit yes.

## An AI-assisted mistake caught in testing

An AI-assisted draft attached a correction to the newest event of the same type. An in-memory replay showed that this could change a different recall. A late syndicated copy of the old figure could then create an extra event. The regression in `tests/test_events.py` checks both behaviors alongside a distinct recall with the same count.

## What breaks at 100,000 articles

| Area | Bottleneck | Next change |
|---|---|---|
| Feed | Six records per page would exceed the 10,000-page safety cap. At four requests per two seconds, a full scan would take at least 2.3 hours before retries. | Store a resumable cursor or ingest changes when the feed supports it. |
| Rebuild | Each ingest loads all current facts and rebuilds derived tables. Story matching can be quadratic for a busy company and event type. | Rebuild only affected companies and index recent events by date and figure. |
| Company matching | Each sentence is checked against the company index. Fuzzy chat matching also grows with the alias list. | Use multi-pattern and trigram indexes. |
| Writes and sessions | SQLite allows one writer at a time, and session rows have no expiry. | Expire inactive sessions and evaluate a concurrent database if write throughput requires it. |
| Model traffic | Ingest time and token use rise with each uncached article and company catalog size. | Route ambiguous cases to the model and send a shortlist of candidate companies. |

## Cost and response time per message

Keyless chat costs zero in model fees. A Windows localhost HTTP run of 30 keyless timeline messages measured 22.5 ms median and 36.4 ms p95. The official checker passed in 46.4 seconds, including ingest and the supplied feed's simulated faults. `evaluation/RESULTS.md` records separate in-process timings for a mix of intents.

With model chat enabled, a fallback classification call is estimated at around 300 input and 30 output tokens. Multiply each token count by the configured provider's rate per token. This estimate was neither billed nor timed against a live provider. `GET /health` exposes usage counters when a model is enabled.

## Verification gaps

- Gemini and OpenAI were verified against local HTTP mocks. One live-model case is skipped in the keyless evaluation.
- The official checker passed with `python run.py` in a fresh Windows Python environment and with Docker Compose. The Docker run also verified repeat ingestion, chat context, and confirmation before deletion.
- The GDELT route passed fixture tests. Live checks on the native and Docker setups returned 502 when the upstream response was unavailable.
- English and Hinglish patterns cover the checked cases. Unfamiliar phrasing, multiple events in one sentence, and low-overlap rewrites can still be missed. Percentage-only results have a null value, and the rules take the last matching row when a table includes several periods.
