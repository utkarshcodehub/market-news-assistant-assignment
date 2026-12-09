"""HTTP layer only. Business logic lives in the other modules so each can be edited on its own.

Endpoints are plain `def` (not async): FastAPI runs them in a thread pool, which suits the
blocking HTTP client and SQLite without extra machinery.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import chat as chat_mod, db, llm_client, pipeline, real_news
from .feed_client import normalise_feed_url
from .ingest import IngestFailed, reset_data, run_ingest

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Market News Assistant")


class IngestRequest(BaseModel):
    feed_url: Optional[str] = None


class ChatRequest(BaseModel):
    # Loose types on purpose: a malformed chat body should get a polite answer, not a 422.
    session_id: Any = "default"
    message: Any = ""


@app.post("/reset")
def reset():
    reset_data()
    return {"status": "ok"}


@app.post("/ingest")
def ingest(request: Optional[IngestRequest] = None):
    feed_url = (request.feed_url if request else None) or os.environ.get("FEED_URL", "http://localhost:9000")
    try:
        normalise_feed_url(feed_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        return run_ingest(feed_url)
    except IngestFailed as exc:
        # Be honest: say the feed could not be read fully, and what we did keep.
        return JSONResponse(status_code=502, content={
            "error": str(exc), "stored": exc.stored, "rejected": exc.rejected})


def _require_company(ticker: str) -> str:
    with db.connect() as conn:
        company = db.get_company(conn, ticker)
    if company is None:
        raise HTTPException(status_code=404, detail="unknown ticker")
    return company["ticker"]


# ---- read endpoints --------------------------------------------------------------------------------------
@app.get("/companies/{ticker}/timeline")
def timeline(ticker: str):
    ticker = _require_company(ticker)
    with db.connect() as conn:
        return {"ticker": ticker, "events": pipeline.timeline(conn, ticker)}


@app.get("/companies/{ticker}/sentiment")
def sentiment(ticker: str):
    ticker = _require_company(ticker)
    with db.connect() as conn:
        return {"ticker": ticker, "articles": pipeline.sentiment(conn, ticker)}


@app.post("/chat")
def chat(request: ChatRequest):
    session = str(request.session_id)[:200] if request.session_id is not None else "default"
    message = request.message if isinstance(request.message, str) else str(request.message or "")
    return chat_mod.respond(session, message)


@app.get("/health")
def health():
    """Not part of the contract: shows which extraction mode is active and model usage counters."""
    return {"status": "ok", "extraction_mode": pipeline.extraction_mode(),
            "model": llm_client.model_name() if llm_client.available() else None, "llm_stats": dict(llm_client.STATS)}


@app.get("/bonus/news")
def bonus_news(query: str = Query(min_length=2, max_length=120), limit: int = Query(default=5, ge=1, le=20)):
    """Read news for a real company independently of the supplied feed."""
    query = " ".join(query.split())
    if len(query) < 2 or not any(character.isalnum() for character in query) or '"' in query:
        raise HTTPException(status_code=422, detail="Provide a company or search phrase without double quotes.")
    try:
        articles = real_news.search(query, limit)
    except real_news.NewsUnavailable as exc:
        if exc.retry_after is not None:
            raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": exc.retry_after}) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"provider": "gdelt", "query": query, "articles": articles}
