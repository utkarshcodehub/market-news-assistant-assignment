"""HTTP layer only. Business logic lives in the other modules so each can be edited on its own.

Endpoints are plain `def` (not async): FastAPI runs them in a thread pool, which suits the
blocking HTTP client and SQLite without extra machinery.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import chat as chat_mod, db, llm_client, pipeline
from .feed_client import normalise_feed_url
from .ingest import IngestFailed, run_ingest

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
    with db.connect() as conn:
        db.reset_all(conn)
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
