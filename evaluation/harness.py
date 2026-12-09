"""Shared helpers for tests and the evaluation runner: load data straight into a database
(no network) using the SAME validation, storage and pipeline code that /ingest uses."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import chat, config, db, pipeline  # noqa: E402
from app.validation import validate_record  # noqa: E402


def load(companies: list, articles: list) -> list:
    """Validate + store + run the pipeline. Returns the list of rejected ids."""
    rejected = []
    with db.connect() as conn:
        db.reset_all(conn)
        db.replace_companies(conn, companies)
        for raw in articles:
            rec, _ = validate_record(raw)
            if rec is None:
                if isinstance(raw, dict) and raw.get("id") is not None and str(raw["id"]) not in rejected:
                    rejected.append(str(raw["id"]))
                continue
            db.upsert_article(conn, rec)
    pipeline.run()
    return rejected


def load_sample() -> list:
    data = json.loads((ROOT / "feed" / "data.json").read_text(encoding="utf-8"))
    return load(data["companies"], data["articles"])


def ask(session: str, message: str) -> dict:
    return chat.respond(session, message)
