"""Ingestion: read every feed page, validate each record, store the winners.

Properties this module guarantees:
  * Idempotent: running it twice gives the same database (upsert by id, highest version wins).
  * Resume-safe: each page is committed on its own, so a failure late in the run keeps earlier pages.
  * Overlap-safe: the feed repeats one record between pages; the upsert makes that harmless.
  * Only one ingest runs at a time (a lock), so two requests cannot interleave writes.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, List, Optional

from . import db, pipeline
from .feed_client import FeedClient, FeedError
from .validation import validate_record

log = logging.getLogger("ingest")
_ingest_lock = threading.Lock()


class IngestFailed(Exception):
    """The feed could not be read to the end. Carries what was stored before the failure."""

    def __init__(self, message: str, stored: int, rejected: List[str]):
        super().__init__(message)
        self.stored = stored
        self.rejected = rejected


def reset_data() -> None:
    with _ingest_lock, db.connect() as conn:
        db.reset_all(conn)


def run_ingest(feed_url: str, sleep: Optional[Callable[[float], None]] = None) -> dict:
    client = FeedClient(feed_url, **({"sleep": sleep} if sleep else {}))
    rejected: List[str] = []
    with _ingest_lock:
        try:
            with db.connect() as conn:
                db.replace_companies(conn, client.companies())
            for cursor, records in client.pages():
                with db.connect() as conn:  # one transaction per page
                    for raw in records:
                        record, reason = validate_record(raw)
                        if record is None:
                            rejected_id = raw.get("id") if isinstance(raw, dict) else None
                            log.info("rejected %r: %s", rejected_id, reason)
                            # A record with no usable id cannot be named in the response.
                            if isinstance(rejected_id, (str, int)) and not isinstance(rejected_id, bool) \
                                    and str(rejected_id).strip() and str(rejected_id) not in rejected:
                                rejected.append(str(rejected_id))
                            continue
                        db.upsert_article(conn, record)
        except FeedError as exc:
            try:
                pipeline.run()   # whatever was stored is still usable
            except Exception:    # noqa: BLE001 - never mask the feed error
                log.exception("pipeline failed after partial ingest")
            with db.connect() as conn:
                stored = db.count_articles(conn)
            raise IngestFailed(str(exc), stored, rejected) from exc
        pipeline.run()   # extraction + derived tables, so the GET endpoints are instant
        with db.connect() as conn:
            stored = db.count_articles(conn)
    log.info("ingest done: %d stored, %d rejected, %s", stored, len(rejected), client.stats)
    return {"stored": stored, "rejected": rejected}
