"""Glue: stored articles -> facts (rules or model, cached) -> derived events and sentiment tables.

run() is called at the end of every /ingest. It is idempotent and safe to call any time.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Dict, List, Optional, Tuple

from . import config, db, events as events_mod, llm_client, llm_extractor, rules_extractor
from .companies import CompanyIndex, companies_from_rows

log = logging.getLogger("pipeline")
EXTRACTOR_VERSION = "2"


def extraction_mode() -> str:
    """'llm' only when asked for AND a key exists. No key always means rules."""
    if config.EXTRACTOR == "rules":
        return "rules"
    return "llm" if llm_client.available() else "rules"


def _mode_key(mode: str) -> str:
    return "rules" if mode == "rules" else "llm:%s:%s" % (llm_client.provider(), llm_client.model_name())


def _context_key(content_hash: str, mode_key: str, companies_sig: str) -> str:
    return hashlib.sha256(f"{EXTRACTOR_VERSION}|{content_hash}|{mode_key}|{companies_sig}".encode()).hexdigest()


def _companies_sig(rows) -> str:
    return hashlib.sha256(json.dumps([[r["ticker"], r["name"], r["aliases"]] for r in rows]).encode()).hexdigest()


def _extract_rules(article: dict, index: CompanyIndex) -> dict:
    result = rules_extractor.extract(article["headline"], article["body"], index)
    return {"findings": result.findings, "flags": result.flags, "extractor": "rules", "degraded": 0}


def _extract_llm(article: dict, index: CompanyIndex, deadline: float) -> dict:
    try:
        result = llm_extractor.extract(article["headline"], article["body"], index, deadline)
        return {"findings": result.findings, "flags": result.flags, "extractor": _mode_key("llm"), "degraded": 0}
    except (llm_client.LLMError, ValueError) as exc:
        log.warning("model extraction failed for %s (%s); using rules", article["id"], exc)
        fallback = _extract_rules(article, index)
        fallback["extractor"] = "rules-fallback"
        fallback["flags"] = fallback["flags"] + ["llm_failed"]
        fallback["degraded"] = 1
        return fallback


def run() -> dict:
    """Bring facts and derived tables up to date. Returns small stats (also useful in tests)."""
    mode = extraction_mode()
    mode_key = _mode_key(mode)
    started = time.time()
    with db.connect() as conn:
        company_rows = db.all_companies(conn)
        articles = [dict(r) for r in conn.execute(
            "SELECT id, headline, body, published_at, content_hash FROM articles WHERE status = 'published'")]
        cached = {r["article_id"]: (r["context_key"], r["degraded"])
                  for r in conn.execute("SELECT article_id, context_key, degraded FROM article_facts")}
    index = CompanyIndex(companies_from_rows(company_rows))
    sig = _companies_sig(company_rows)

    todo = []
    for a in articles:
        key = _context_key(a["content_hash"], mode_key, sig)
        have = cached.get(a["id"])
        if have and have[0] == key and not (have[1] and mode == "llm"):
            continue
        todo.append((a, key))

    fresh: Dict[str, Tuple[str, dict]] = {}
    if mode == "rules":
        for a, key in todo:
            fresh[a["id"]] = (key, _extract_rules(a, index))
    elif todo:
        deadline = time.time() + config.LLM_BUDGET_SECONDS
        pool = ThreadPoolExecutor(max_workers=max(1, config.LLM_WORKERS))
        futures = {pool.submit(_extract_llm, a, index, deadline): (a, key) for a, key in todo}
        done, pending = wait(futures, timeout=config.LLM_BUDGET_SECONDS + 5)
        for fut in done:
            a, key = futures[fut]
            fresh[a["id"]] = (key, fut.result())
        for fut in pending:                       # over budget: rules, flagged degraded, retried next run
            a, key = futures[fut]
            fut.cancel()
            fb = _extract_rules(a, index)
            fb.update(extractor="rules-fallback", degraded=1, flags=fb["flags"] + ["llm_budget"])
            fresh[a["id"]] = (key, fb)
        pool.shutdown(wait=False, cancel_futures=True)

    with db.connect() as conn:
        live_ids = {a["id"] for a in articles}
        for stale in [r[0] for r in conn.execute("SELECT article_id FROM article_facts")]:
            if stale not in live_ids:             # withdrawn, replaced by a rejected record, or reset
                conn.execute("DELETE FROM article_facts WHERE article_id = ?", (stale,))
        for article_id, (key, facts) in fresh.items():
            conn.execute("INSERT OR REPLACE INTO article_facts (article_id, context_key, extractor, degraded, facts_json) "
                         "VALUES (?, ?, ?, ?, ?)",
                         (article_id, key, facts["extractor"], facts["degraded"],
                          json.dumps({"findings": facts["findings"], "flags": facts["flags"]}, ensure_ascii=False)))
        rebuild_derived(conn)
    stats = {"mode": mode, "articles": len(articles), "extracted": len(fresh), "seconds": round(time.time() - started, 3)}
    log.info("pipeline: %s", stats)
    return stats


def rebuild_derived(conn) -> None:
    """Recompute events + sentiment from the cached facts of currently valid articles."""
    valid_tickers = {r["ticker"] for r in db.all_companies(conn)}
    deleted = db.deleted_tickers(conn)
    items: List[dict] = []
    rows = conn.execute(
        "SELECT a.id, a.published_at, f.facts_json FROM articles a JOIN article_facts f ON f.article_id = a.id "
        "WHERE a.status = 'published'")
    for row in rows:
        for finding in json.loads(row["facts_json"])["findings"]:
            if finding["ticker"] in valid_tickers and finding["ticker"] not in deleted:
                items.append({"article_id": row["id"], "published_at": row["published_at"], "finding": finding})
    conn.execute("DELETE FROM events")
    conn.execute("DELETE FROM sentiments")
    for ticker, evs in events_mod.build_events(items).items():
        for e in evs:
            conn.execute("INSERT INTO events (ticker, event_type, status, value, date, article_ids) VALUES (?,?,?,?,?,?)",
                         (ticker, e["event_type"], e["status"], e["value"], e["date"], json.dumps(e["article_ids"])))
    for position, row in enumerate(events_mod.sentiment_rows(items)):
        conn.execute("INSERT OR REPLACE INTO sentiments (article_id, ticker, sentiment, quote, position) VALUES (?,?,?,?,?)",
                     (row["article_id"], row["ticker"], row["sentiment"], row["quote"], position))


# ---- read side ----------------------------------------------------------------------------------------
def timeline(conn, ticker: str) -> List[dict]:
    out = []
    for r in conn.execute("SELECT * FROM events WHERE ticker = ? ORDER BY date, id", (ticker,)):
        value = r["value"]
        out.append({"event_type": r["event_type"], "status": r["status"],
                    "value": int(value) if value is not None and float(value).is_integer() else value,
                    "date": r["date"], "article_ids": json.loads(r["article_ids"])})
    return out


def sentiment(conn, ticker: str) -> List[dict]:
    return [{"article_id": r["article_id"], "sentiment": r["sentiment"], "quote": r["quote"]}
            for r in conn.execute("SELECT * FROM sentiments WHERE ticker = ? ORDER BY position", (ticker,))]


def delete_company(conn, ticker: str) -> dict:
    """Forget one company. Other companies keep their data, even when they share an article."""
    sentiments_rows = conn.execute("SELECT article_id FROM sentiments WHERE ticker = ?", (ticker,)).fetchall()
    article_ids = [r["article_id"] for r in sentiments_rows]
    conn.execute("INSERT OR IGNORE INTO deleted_tickers (ticker) VALUES (?)", (ticker,))
    removed_events = conn.execute("SELECT COUNT(*) FROM events WHERE ticker = ?", (ticker,)).fetchone()[0]
    # raw articles that were ONLY about this company are removed; shared ones stay for the others
    for article_id in article_ids:
        others = conn.execute("SELECT COUNT(*) FROM sentiments WHERE article_id = ? AND ticker != ?",
                              (article_id, ticker)).fetchone()[0]
        if others == 0:
            conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
            conn.execute("DELETE FROM article_facts WHERE article_id = ?", (article_id,))
    rebuild_derived(conn)
    return {"articles": article_ids, "events": removed_events}
