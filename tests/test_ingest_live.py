"""End-to-end ingestion against the real, unedited feed/server.py (slow page, 429, 500, truncation and all)."""
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app

client = TestClient(app)


def articles():
    with db.connect() as conn:
        return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM articles")}


def test_sample_feed_end_to_end(start_feed):
    url = start_feed()
    client.post("/reset")
    result = client.post("/ingest", json={"feed_url": url}).json()

    assert sorted(result["rejected"]) == ["n011", "n017", "n023"]
    stored = articles()
    assert result["stored"] == len(stored) == 22
    assert stored["n006"]["version"] == 2                      # newer version replaced the old one
    assert "165" in stored["n006"]["body"] or "165" in stored["n006"]["headline"]
    assert stored["n010"]["status"] == "withdrawn"            # kept, but marked withdrawn
    assert stored["n024"]["status"] == "published"            # the word 'withdrawal' in text changes nothing
    assert not {"n011", "n017", "n023"} & set(stored)         # rejected ones are not stored


def test_ingesting_twice_changes_nothing(start_feed):
    url = start_feed()
    first = client.post("/ingest", json={"feed_url": url}).json()
    snapshot = articles()
    second = client.post("/ingest", json={"feed_url": url}).json()
    assert first == second
    assert articles() == snapshot  # byte-for-byte identical, even ingested_at (equal versions are no-ops)
    assert len(articles()) == first["stored"]


def test_reset_clears_everything(start_feed):
    url = start_feed()
    client.post("/ingest", json={"feed_url": url})
    assert client.post("/reset").json() == {"status": "ok"}
    assert articles() == {}
    assert client.get("/companies/KOVM/timeline").status_code == 404


def test_different_data_is_handled_without_hardcoding(start_feed):
    """A tiny made-up feed with its own quirks: lower version after higher, whitespace-only headline,
    numeric id, id-less record, date-only timestamp."""
    data = {
        "companies": [{"ticker": "ZZZ", "name": "Zed Zero Ltd", "aliases": ["Zed"]}],
        "articles": [
            {"id": "x1", "version": 3, "status": "published", "headline": "H3", "body": "B3", "source": "s", "published_at": "2026-01-01"},
            {"id": "x1", "version": 2, "status": "published", "headline": "H2", "body": "B2", "source": "s", "published_at": "2026-01-01"},
            {"id": "x2", "version": 1, "status": "published", "headline": "   ", "body": "B", "source": "s", "published_at": "2026-01-01"},
            {"id": 77, "version": 1, "status": "published", "headline": "Numeric id", "body": "B", "source": "s", "published_at": "2026-01-02T00:00:00Z"},
            {"version": 1, "status": "published", "headline": "No id", "body": "B", "source": "s", "published_at": "2026-01-01"},
            {"id": "x3", "version": 1, "status": "published", "headline": "Bad date", "body": "B", "source": "s", "published_at": "31-12-2026"},
        ],
    }
    url = start_feed(data)
    result = client.post("/ingest", json={"feed_url": url}).json()
    assert sorted(result["rejected"]) == ["x2", "x3"]
    stored = articles()
    assert stored["x1"]["headline"] == "H3"       # highest version wins even when it arrives first
    assert "77" in stored and result["stored"] == 2
    assert client.get("/companies/zzz/timeline").json() == {"ticker": "ZZZ", "events": []}  # case-insensitive


def test_unreachable_feed_returns_502_not_crash(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "MAX_ATTEMPTS", 2)
    monkeypatch.setattr(config, "BACKOFF_BASE", 0.01)
    response = client.post("/ingest", json={"feed_url": "http://127.0.0.1:1"})
    assert response.status_code == 502 and "error" in response.json()


@pytest.mark.parametrize("bad", ["file:///etc/passwd", "not a url"])
def test_bad_feed_url_is_400(bad):
    assert client.post("/ingest", json={"feed_url": bad}).status_code == 400
