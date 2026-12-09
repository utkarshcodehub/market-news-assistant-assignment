import json

import requests
from fastapi.testclient import TestClient

from app import real_news
from app.main import app


def reply(status, data, headers=None):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response._content = json.dumps(data).encode("utf-8")
    return response


def test_bonus_returns_source_links_and_deduplicates(monkeypatch):
    item = {"title": "Toyota update", "url": "https://example.com/article", "seendate": "20261120T102000Z"}

    def fake_get(url, *, params, timeout):
        assert url == real_news.GDELT_URL
        assert params["query"] == '"Toyota Motor"' and params["maxrecords"] == 3
        return reply(200, {"articles": [item, item, {"url": "javascript:example", "title": "invalid"}]})

    monkeypatch.setattr(real_news.requests, "get", fake_get)
    response = TestClient(app).get("/bonus/news", params={"query": "Toyota Motor", "limit": 3})
    assert response.status_code == 200
    assert response.json()["articles"] == [
        {"title": item["title"], "url": item["url"], "domain": "example.com",
         "seen_at": item["seendate"], "language": None},
    ]


def test_bonus_propagates_provider_rate_limit(monkeypatch):
    monkeypatch.setattr(real_news.requests, "get", lambda *_, **kwargs: reply(429, {}, {"Retry-After": "9"}))
    response = TestClient(app).get("/bonus/news?query=Toyota")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "9"


def test_bonus_distinguishes_empty_results_from_unexpected_provider_response(monkeypatch):
    responses = iter([reply(200, {"articles": []}), reply(200, {"unexpected": []})])
    monkeypatch.setattr(real_news.requests, "get", lambda *_, **kwargs: next(responses))
    client = TestClient(app)
    assert client.get("/bonus/news?query=Toyota").json()["articles"] == []
    assert client.get("/bonus/news?query=Toyota").status_code == 502
