"""Talks to the news feed and survives its bad behaviour.

Handled: 429 (honours Retry-After), 5xx, timeouts, connection errors, truncated or invalid JSON,
and a feed that never ends. Each request is retried with exponential backoff, and the timeout
grows with every attempt so one slow page cannot sink the whole run.
"""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from . import config

log = logging.getLogger("feed")


class FeedError(Exception):
    """The feed could not be read even after retries."""


def normalise_feed_url(feed_url: Any) -> str:
    """Accept only http(s) URLs. The URL comes from a caller, so it is untrusted input."""
    if not isinstance(feed_url, str):
        raise ValueError("feed_url must be a string")
    parsed = urlparse(feed_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("feed_url must be an http(s) URL")
    url = feed_url.strip().rstrip("/")
    if config.FEED_LOCALHOST_ALIAS and parsed.hostname in ("localhost", "127.0.0.1"):
        port = ":%d" % parsed.port if parsed.port else ""
        url = "%s://%s%s%s" % (parsed.scheme, config.FEED_LOCALHOST_ALIAS, port, parsed.path.rstrip("/"))
    return url


def _retry_after_seconds(response: requests.Response) -> float:
    header = response.headers.get("Retry-After", "1")
    try:
        value = float(header)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(header)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            value = (retry_at - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            value = 1.0
    return max(0.0, min(value, config.RETRY_AFTER_CAP))


class FeedClient:
    def __init__(self, base_url: str, api_key: str = config.FEED_API_KEY,
                 sleep: Callable[[float], None] = time.sleep,
                 session: Optional[requests.Session] = None):
        self.base_url = normalise_feed_url(base_url)
        self.headers = {"X-Api-Key": api_key}
        self._sleep = sleep
        self._session = session or requests.Session()
        self.stats = {"requests": 0, "retries": 0, "rate_limited": 0}

    # ---- one request, with retries -------------------------------------------------
    def _get_json(self, path: str, valid: Callable[[Any], bool],
                  params: Optional[Dict[str, str]] = None) -> dict:
        url = self.base_url + path
        last_problem = "unknown"
        for attempt in range(1, config.MAX_ATTEMPTS + 1):
            timeout = min(config.BASE_TIMEOUT * attempt, config.MAX_TIMEOUT)
            delay: Optional[float] = None
            self.stats["requests"] += 1
            try:
                response = self._session.get(url, params=params, headers=self.headers, timeout=timeout)
                if response.status_code == 429:
                    self.stats["rate_limited"] += 1
                    delay = _retry_after_seconds(response)
                    last_problem = "429 rate limited"
                elif response.status_code >= 500:
                    last_problem = "HTTP %d" % response.status_code
                elif response.status_code in (401, 403):
                    raise FeedError("feed rejected our API key (HTTP %d)" % response.status_code)
                elif response.status_code >= 400:
                    raise FeedError("feed returned HTTP %d for %s" % (response.status_code, path))
                else:
                    try:
                        data = response.json()
                    except ValueError:  # truncated or invalid JSON
                        last_problem = "invalid JSON body"
                    else:
                        if valid(data):
                            return data
                        last_problem = "invalid response structure"
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError,
                    requests.exceptions.ContentDecodingError) as exc:
                last_problem = type(exc).__name__
            if attempt == config.MAX_ATTEMPTS:
                break
            self.stats["retries"] += 1
            if delay is None:  # exponential backoff with jitter for everything except 429
                delay = min(config.BACKOFF_BASE * (2 ** (attempt - 1)), config.BACKOFF_CAP)
                delay += random.uniform(0, delay / 4)
            log.info("retrying %s after %.2fs (%s, attempt %d)", path, delay, last_problem, attempt)
            self._sleep(delay)
        raise FeedError("gave up on %s after %d attempts (%s)" % (path, config.MAX_ATTEMPTS, last_problem))

    # ---- the two things we read ------------------------------------------------------
    def companies(self) -> List[dict]:
        data = self._get_json("/v1/companies", lambda data: isinstance(data, dict)
                              and isinstance(data.get("companies"), list))
        return [row for row in data["companies"] if isinstance(row, dict)]

    @staticmethod
    def _valid_page(data: Any) -> bool:
        return (isinstance(data, dict) and isinstance(data.get("articles"), list)
                and "next_cursor" in data
                and (data["next_cursor"] is None or isinstance(data["next_cursor"], str)))

    def pages(self) -> Iterator[Tuple[Optional[str], List[Any]]]:
        """Yield (cursor, records) for every page, following next_cursor until it is null."""
        cursor: Optional[str] = None
        seen_cursors = set()
        for _ in range(config.MAX_PAGES):
            params = {"cursor": cursor} if cursor is not None else None
            data = self._get_json("/v1/news", self._valid_page, params)
            yield cursor, data["articles"]
            following = data["next_cursor"]
            if following is None:
                return
            if following in seen_cursors or following == cursor:
                raise FeedError("feed returned a repeating cursor %r" % following)
            seen_cursors.add(following)
            cursor = following
        raise FeedError("stopped after %d pages" % config.MAX_PAGES)
