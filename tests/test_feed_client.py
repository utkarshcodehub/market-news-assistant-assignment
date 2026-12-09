import json

import pytest
import requests

from app import config
from app.feed_client import FeedClient, FeedError, normalise_feed_url


class Resp:
    def __init__(self, status=200, payload=None, text=None, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._payload, self._text = payload, text

    def json(self):
        if self._text is not None:
            return json.loads(self._text)
        return self._payload


class FakeSession:
    """Plays back a script of responses/exceptions, one per request."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout, "headers": headers})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client(script):
    sleeps = []
    c = FeedClient("http://feed", sleep=sleeps.append, session=FakeSession(script))
    return c, sleeps


def test_api_key_header_sent():
    c, _ = client([Resp(payload={"companies": []})])
    c.companies()
    assert c._session.calls[0]["headers"] == {"X-Api-Key": "demo-key"}


def test_429_honours_retry_after():
    c, sleeps = client([Resp(429, headers={"Retry-After": "3"}), Resp(payload={"companies": [{"ticker": "A"}]})])
    assert c.companies() == [{"ticker": "A"}]
    assert sleeps == [3.0] and c.stats["rate_limited"] == 1


def test_retry_after_is_capped():
    c, sleeps = client([Resp(429, headers={"Retry-After": "99999"}), Resp(payload={"companies": []})])
    c.companies()
    assert sleeps == [config.RETRY_AFTER_CAP]


def test_500_then_success():
    c, sleeps = client([Resp(500), Resp(payload={"companies": []})])
    c.companies()
    assert len(sleeps) == 1


def test_timeout_grows_each_attempt():
    c, _ = client([requests.Timeout(), requests.Timeout(), Resp(payload={"companies": []})])
    c.companies()
    timeouts = [call["timeout"] for call in c._session.calls]
    assert timeouts == sorted(timeouts) and timeouts[0] < timeouts[-1]


def test_truncated_json_is_retried():
    c, _ = client([Resp(text='{"articles": [{"id": "n0'), Resp(payload={"articles": [], "next_cursor": None})])
    assert list(c.pages()) == [(None, [])]


def test_gives_up_after_max_attempts():
    c, _ = client([Resp(500)] * config.MAX_ATTEMPTS)
    with pytest.raises(FeedError):
        c.companies()


def test_interrupted_body_and_missing_cursor_retry_the_same_page():
    c, _ = client([
        Resp(payload={"articles": [1], "next_cursor": "p2"}),
        requests.exceptions.ChunkedEncodingError("interrupted"),
        Resp(payload={"articles": [2]}),
        Resp(payload={"articles": [2], "next_cursor": None}),
    ])
    assert list(c.pages()) == [(None, [1]), ("p2", [2])]
    assert [call["params"] for call in c._session.calls] == [None, {"cursor": "p2"}, {"cursor": "p2"}, {"cursor": "p2"}]


def test_bad_key_is_not_retried():
    c, sleeps = client([Resp(401)])
    with pytest.raises(FeedError):
        c.companies()
    assert sleeps == []


def test_pages_follow_cursor_until_null():
    c, _ = client([Resp(payload={"articles": [1], "next_cursor": "1"}),
                   Resp(payload={"articles": [2], "next_cursor": None})])
    assert list(c.pages()) == [(None, [1]), ("1", [2])]
    assert c._session.calls[1]["params"] == {"cursor": "1"}


def test_repeating_cursor_stops_instead_of_looping_forever():
    c, _ = client([Resp(payload={"articles": [], "next_cursor": "1"})] * 3)
    with pytest.raises(FeedError):
        list(c.pages())


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x", "localhost:9000", "", None, 5])
def test_non_http_feed_urls_rejected(url):
    with pytest.raises(ValueError):
        normalise_feed_url(url)


def test_localhost_rewritten_only_when_alias_set(monkeypatch):
    assert normalise_feed_url("http://localhost:9000") == "http://localhost:9000"
    monkeypatch.setattr(config, "FEED_LOCALHOST_ALIAS", "host.docker.internal")
    assert normalise_feed_url("http://localhost:9000/") == "http://host.docker.internal:9000"
    assert normalise_feed_url("http://127.0.0.1:9000") == "http://host.docker.internal:9000"
    assert normalise_feed_url("http://feed.example.com:9000") == "http://feed.example.com:9000"
