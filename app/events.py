"""Findings from many articles -> one timeline per company.

This is a pure function (no database, no network): same input, same output. Everything stateful
(withdrawals, deletion, re-ingest, newer versions) is handled by simply running it again on the
current set of valid articles. That is why the pipeline recomputes instead of patching old state.

Rules, in plain words
  * Articles are processed oldest first, so a correction always comes after what it corrects.
  * correction : update the most recent event of the same type with the new figure; add the article.
  * denial     : mark the most recent same-type RUMOUR as denied; with no rumour to deny, a denied event.
  * rumour     : repeat of the same rumour joins it; otherwise a new rumour event.
  * plain report: joins an existing event if it is the same story (same type and same figure, close in
                  time); otherwise it confirms a waiting rumour of that type; otherwise it is a new event.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Dict, List, Optional

SAME_VALUE_DAYS = 30        # equal non-empty figures within this many days are the same story
NO_VALUE_DAYS = 3           # events without a figure must be this close to be the same story
SIMILAR_TEXT_DAYS = 14      # ... or this close if their wording is very similar
CORRECTION_LOOKBACK_DAYS = 60
DENIAL_LOOKBACK_DAYS = 90
RUMOUR_CONFIRM_DAYS = 60


def day_of(published_at: str) -> date:
    """The calendar date AS WRITTEN in the timestamp. We do not convert time zones, because
    converting 2026-11-03T01:00:00+05:30 to UTC would move it to the 2nd."""
    return datetime.strptime(published_at.strip()[:10], "%Y-%m-%d").date()


def _sort_key(item: dict):
    return (item["published_at"], item["article_id"])


def _tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {"the", "a", "an", "of", "to", "in", "and", "for", "on"}


def _similar(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _gap(a: date, b: date) -> int:
    return abs((a - b).days)


class _Event(dict):
    pass


def build_events(items: List[dict]) -> Dict[str, List[dict]]:
    """items: {article_id, published_at, finding}. Returns ticker -> list of events (dicts)."""
    per_ticker: Dict[str, List[_Event]] = {}
    for item in sorted(items, key=_sort_key):
        finding = item["finding"]
        etype = finding.get("event_type")
        if not etype:
            continue
        ticker, when = finding["ticker"], day_of(item["published_at"])
        events = per_ticker.setdefault(ticker, [])
        cue, value, quote, art = finding.get("cue", "report"), finding.get("value"), finding.get("quote", ""), item["article_id"]

        def latest(pred, within):
            pool = [e for e in events if e["event_type"] == etype and pred(e) and _gap(e["_last"], when) <= within]
            return max(pool, key=lambda e: e["_last"]) if pool else None

        def join(event: _Event, new_value=None, new_status=None):
            if art not in event["article_ids"]:
                event["article_ids"].append(art)
            if new_value is not None:
                event["value"] = new_value
            if new_status:
                event["status"] = new_status
            event["_last"] = max(event["_last"], when)
            event["_quotes"].append(quote)

        def create(status: str):
            events.append(_Event(event_type=etype, status=status, value=value, date=when.isoformat(),
                                 article_ids=[art], _last=when, _quotes=[quote]))

        if cue == "correction":
            target = latest(lambda e: True, CORRECTION_LOOKBACK_DAYS)
            if target:
                join(target, new_value=value)       # the corrected figure replaces the old one
            else:
                create("confirmed")
        elif cue == "denial":
            target = latest(lambda e: e["status"] == "rumour", DENIAL_LOOKBACK_DAYS)
            if target:
                join(target, new_status="denied")
            else:
                create("denied")
        elif cue == "rumour":
            target = next((e for e in reversed(events) if e["event_type"] == etype and e["status"] == "rumour"
                           and _compatible(e, value, quote, when)), None)
            if target:
                join(target, new_value=value)
            else:
                create("rumour")
        else:  # plain report
            same = next((e for e in reversed(events) if e["event_type"] == etype and e["status"] == "confirmed"
                         and _compatible(e, value, quote, when)), None)
            if same:
                join(same, new_value=value if same["value"] is None else None)
                continue
            waiting = latest(lambda e: e["status"] == "rumour", RUMOUR_CONFIRM_DAYS)
            if waiting:
                join(waiting, new_value=value, new_status="confirmed")
            else:
                create("confirmed")

    out: Dict[str, List[dict]] = {}
    for ticker, events in per_ticker.items():
        out[ticker] = [{"event_type": e["event_type"], "status": e["status"], "value": e["value"],
                        "date": e["date"], "article_ids": e["article_ids"]}
                       for e in sorted(events, key=lambda e: (e["date"], e["article_ids"][0]))]
    return out


def _compatible(event: _Event, value, quote: str, when: date) -> bool:
    """Is this article telling the same story as `event`?"""
    gap = _gap(event["_last"], when)
    old = event["value"]
    if old is not None and value is not None:
        return old == value and gap <= SAME_VALUE_DAYS
    if old is None and value is None:
        if gap <= NO_VALUE_DAYS:
            return True
        return gap <= SIMILAR_TEXT_DAYS and max(_similar(q, quote) for q in event["_quotes"]) >= 0.6
    return gap <= NO_VALUE_DAYS          # one side has no figure: same story only if very close in time


def sentiment_rows(items: List[dict]) -> List[dict]:
    """One row per (article, company), oldest article first."""
    rows = []
    for item in sorted(items, key=_sort_key):
        f = item["finding"]
        rows.append({"article_id": item["article_id"], "ticker": f["ticker"],
                     "sentiment": f["sentiment"], "quote": f["quote"]})
    return rows
