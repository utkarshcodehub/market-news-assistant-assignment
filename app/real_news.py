"""Read a list of real news links from the GDELT DOC API."""
from __future__ import annotations

from urllib.parse import urlsplit

import requests

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"


class NewsUnavailable(Exception):
    def __init__(self, message: str, retry_after: str | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def search(query: str, limit: int) -> list[dict]:
    params = {"query": f'"{query}"', "format": "json", "mode": "artlist",
              "maxrecords": limit, "timespan": "7d", "sort": "datedesc"}
    try:
        response = requests.get(GDELT_URL, params=params, timeout=(3, 10))
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "5")
            raise NewsUnavailable("GDELT is rate limiting requests.", retry_after)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise NewsUnavailable("GDELT did not return a usable response.") from exc

    if not isinstance(data, dict) or not isinstance(data.get("articles"), list):
        raise NewsUnavailable("GDELT returned an unexpected response.")
    articles = []
    seen = set()
    for row in data["articles"]:
        if not isinstance(row, dict):
            continue
        url, title = row.get("url"), row.get("title")
        if not isinstance(url, str) or not isinstance(title, str) or not title.strip() or url in seen:
            continue
        try:
            parsed_url = urlsplit(url)
        except ValueError:
            continue
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
            continue
        seen.add(url)
        articles.append({"title": title, "url": url, "domain": parsed_url.hostname,
                         "seen_at": row.get("seendate"), "language": row.get("language")})
        if len(articles) == limit:
            break
    return articles
