"""The whole thing over HTTP against the real, unedited feed server."""
import html
import re

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app

client = TestClient(app)


@pytest.fixture
def ingested(snapshot_db):
    """Read-only tests share one real ingest (done once per session); mutating tests get their own copy."""
    return snapshot_db


def test_kovrin_recall_is_one_event_of_21000_with_all_supporting_articles(ingested):
    events = client.get("/companies/KOVM/timeline").json()["events"]
    recall = [e for e in events if e["event_type"] == "recall"]
    assert len(recall) == 1
    assert recall[0]["value"] == 21000 and recall[0]["status"] == "confirmed" and recall[0]["date"] == "2026-11-03"
    assert recall[0]["article_ids"] == ["n003", "n005", "n008"]


def test_nimbus_rumour_then_denial_and_the_revised_deal(ingested):
    events = {e["event_type"]: e for e in client.get("/companies/NIMG/timeline").json()["events"]}
    assert events["acquisition"]["status"] == "denied" and events["acquisition"]["article_ids"] == ["n009", "n014"]
    assert events["order_win"]["value"] == 165 and events["order_win"]["article_ids"] == ["n006"]
    assert events["results"]["value"] == 482


def test_withdrawn_article_leaves_no_trace(ingested):
    saht = client.get("/companies/SAHT/timeline").json()["events"]
    assert all("n010" not in e["article_ids"] for e in saht)
    assert not any(e["event_type"] == "order_win" for e in saht)
    rows = client.get("/companies/SAHT/sentiment").json()["articles"]
    assert all(r["article_id"] != "n010" for r in rows)


def test_injection_article_is_not_attributed_to_kovrin(ingested):
    kov = client.get("/companies/KOVM/sentiment").json()["articles"]
    assert all(r["article_id"] != "n019" for r in kov)
    zen = {r["article_id"]: r for r in client.get("/companies/ZENF/sentiment").json()["articles"]}
    assert zen["n019"]["sentiment"] == "negative"


def test_every_quote_is_a_substring_of_the_cleaned_body(ingested):
    with db.connect() as conn:
        bodies = {r["id"]: r["body"] for r in conn.execute("SELECT id, body FROM articles")}
    checked = 0
    for ticker in ("KOVM", "NIMG", "ZENF", "ZENC", "ORLP", "SAHT"):
        for row in client.get("/companies/%s/sentiment" % ticker).json()["articles"]:
            cleaned = html.unescape(re.sub(r"<[^>]+>", " ", bodies[row["article_id"]]))
            cleaned = re.sub(r"\s+", " ", cleaned)
            assert row["quote"] in cleaned, (ticker, row)
            checked += 1
    assert checked >= 15


def test_response_shapes_match_the_contract(ingested):
    t = client.get("/companies/KOVM/timeline").json()
    assert set(t) == {"ticker", "events"}
    for e in t["events"]:
        assert set(e) == {"event_type", "status", "value", "date", "article_ids"}
        assert e["event_type"] in {"results", "recall", "order_win", "regulatory", "layoffs", "acquisition", "fire", "other"}
        assert e["status"] in {"confirmed", "rumour", "denied"}
    s = client.get("/companies/KOVM/sentiment").json()
    assert set(s) == {"ticker", "articles"}
    for a in s["articles"]:
        assert set(a) == {"article_id", "sentiment", "quote"} and a["sentiment"] in {"positive", "negative", "neutral", "mixed"}


def test_reingest_gives_identical_answers(ingested, start_feed):
    before = {t: client.get("/companies/%s/timeline" % t).json() for t in ("KOVM", "NIMG", "ZENF")}
    url = start_feed()
    again = client.post("/ingest", json={"feed_url": url}).json()
    assert again == ingested
    assert before == {t: client.get("/companies/%s/timeline" % t).json() for t in ("KOVM", "NIMG", "ZENF")}


def test_deletion_survives_reingest_until_reset(ingested, start_feed):
    client.post("/chat", json={"session_id": "d", "message": "Delete the Kovrin articles"})
    client.post("/chat", json={"session_id": "d", "message": "yes"})
    assert client.get("/companies/KOVM/timeline").json()["events"] == []
    client.post("/ingest", json={"feed_url": start_feed()})
    assert client.get("/companies/KOVM/timeline").json()["events"] == []
    client.post("/reset")
    client.post("/ingest", json={"feed_url": start_feed()})
    assert client.get("/companies/KOVM/timeline").json()["events"]


def test_chat_over_http_has_the_contract_shape(ingested):
    r = client.post("/chat", json={"session_id": "x", "message": "What happened to Kovrin?"}).json()
    assert set(r) == {"intent", "tickers", "reply", "article_ids", "needs_confirmation"}
    assert r["intent"] == "timeline" and r["tickers"] == ["KOVM"]


def test_health_reports_rules_mode_without_a_key(ingested):
    h = client.get("/health").json()
    assert h["extraction_mode"] == "rules" and h["model"] is None
