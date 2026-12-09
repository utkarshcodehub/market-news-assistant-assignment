"""Findings from many articles -> one timeline per company.

This is a pure function (no database, no network): same input, same output. Everything stateful
(withdrawals, deletion, re-ingest, newer versions) is handled by simply running it again on the
current set of valid articles. That is why the pipeline recomputes instead of patching old state.

Rules, in plain words
  * Articles are processed oldest first, so a correction always comes after what it corrects.
  * correction : match the story, update its figure, and remember the old figure for late copies.
  * denial     : match a rumour and mark it denied, or record a standalone denial.
  * rumour     : repeat of the same rumour joins it; otherwise a new rumour event.
  * plain report: joins or confirms a matching story, otherwise starts a new event.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Dict, List, Optional

SAME_VALUE_DAYS = 30
SIMILAR_TEXT_DAYS = 14
PARTIAL_VALUE_DAYS = 3
CORRECTION_LOOKBACK_DAYS = 60
DENIAL_LOOKBACK_DAYS = 90
RUMOUR_CONFIRM_DAYS = 60
STORY_WORDS_TO_SKIP = set(
    "the a an of to in and for on as at after was were is it its said reports reported announced "
    "announcement units corrected correction earlier previously revised covers recall recalls recalled recalling "
    "syndicated update now from not instead company firm".split()
)
PREVIOUS_FIGURE = re.compile(r"\b(?:not|from|earlier|previously|instead of)\s+([\d,]+(?:\.\d+)?)\b", re.I)


def day_of(published_at: str) -> date:
    """The calendar date AS WRITTEN in the timestamp. We do not convert time zones, because
    converting 2026-11-03T01:00:00+05:30 to UTC would move it to the 2nd."""
    return datetime.strptime(published_at.strip()[:10], "%Y-%m-%d").date()


def _sort_key(item: dict):
    return (item["published_at"], item["article_id"])


def _tokens(text: str) -> set:
    return set(re.findall(r"[^\W\d_]+", text.casefold())) - STORY_WORDS_TO_SKIP


def _similar(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _gap(a: date, b: date) -> int:
    return abs((a - b).days)


def _match_update(events: List[dict], quote: str, previous_figure: Optional[float] = None) -> Optional[dict]:
    if previous_figure is not None:
        events = [e for e in events if previous_figure in e["_values"]]
    if len(events) <= 1:
        return events[0] if events else None
    ranked = sorted(((_evidence_score(e, quote), i) for i, e in enumerate(events)), reverse=True)
    (best, index), (runner_up, _) = ranked[:2]
    return events[index] if best >= 0.35 and best - runner_up >= 0.1 else None


def _evidence_score(event: dict, quote: str) -> float:
    if not quote:
        return 0.0
    return max(1.0 if quote.casefold() == other.casefold() else _similar(quote, other)
               for other in event["_quotes"])


def build_events(items: List[dict]) -> Dict[str, List[dict]]:
    """items: {article_id, published_at, finding}. Returns ticker -> list of events (dicts)."""
    per_ticker: Dict[str, Dict[str, List[dict]]] = {}
    for item in sorted(items, key=_sort_key):
        finding = item["finding"]
        etype = finding.get("event_type")
        if not etype:
            continue
        ticker, when = finding["ticker"], day_of(item["published_at"])
        events = per_ticker.setdefault(ticker, {}).setdefault(etype, [])
        cue, value = finding.get("cue", "report"), finding.get("value")
        quote = finding.get("event_quote") or finding.get("quote", "")
        art = item["article_id"]

        def recent(within):
            return [e for e in events if _gap(e["_last"], when) <= within]

        def matching(statuses):
            matches = [e for e in recent(SAME_VALUE_DAYS)
                       if e["status"] in statuses and _compatible(e, value, quote, when)]
            return _match_update(matches, quote)

        def join(event: dict, new_value=None, new_status=None):
            if art not in event["article_ids"]:
                event["article_ids"].append(art)
            if new_value is not None:
                event["value"] = new_value
                event["_values"].add(new_value)
            if new_status:
                event["status"] = new_status
            event["_last"] = max(event["_last"], when)
            event["_quotes"].append(quote)

        def create(status: str):
            events.append(dict(event_type=etype, status=status, value=value, date=when.isoformat(),
                               article_ids=[art], _last=when, _quotes=[quote],
                               _values={value} if value is not None else set()))

        if cue == "correction":
            old = PREVIOUS_FIGURE.search(quote)
            old_value = float(old.group(1).replace(",", "")) if old and old.group(1).strip(",") else None
            target = _match_update(recent(CORRECTION_LOOKBACK_DAYS), quote, old_value)
            if target:
                join(target, new_value=value)       # the corrected figure replaces the old one
            else:
                create("confirmed")
        elif cue == "denial":
            target = _match_update([e for e in recent(DENIAL_LOOKBACK_DAYS) if e["status"] == "rumour"], quote)
            target = target or matching({"denied"})
            if target:
                join(target, new_status="denied")
            else:
                create("denied")
        elif cue == "rumour":
            target = matching({"rumour", "confirmed", "denied"})
            if target:
                join(target, new_value=value if target["status"] == "rumour" else None)
            else:
                create("rumour")
        else:  # plain report
            same = matching({"confirmed"})
            if same:
                join(same, new_value=value if same["value"] is None else None)
                continue
            waiting = _match_update([e for e in recent(RUMOUR_CONFIRM_DAYS) if e["status"] == "rumour"], quote)
            if waiting:
                join(waiting, new_value=value, new_status="confirmed")
            else:
                create("confirmed")

    out: Dict[str, List[dict]] = {}
    for ticker, groups in per_ticker.items():
        events = [event for group in groups.values() for event in group]
        out[ticker] = [{"event_type": e["event_type"], "status": e["status"], "value": e["value"],
                        "date": e["date"], "article_ids": e["article_ids"]}
                       for e in sorted(events, key=lambda e: (e["date"], e["article_ids"][0]))]
    return out


def _compatible(event: dict, value, quote: str, when: date) -> bool:
    """Is this article telling the same story as `event`?"""
    gap = _gap(event["_last"], when)
    known_values = event["_values"]
    if known_values and value is not None:
        if value not in known_values or gap > SAME_VALUE_DAYS:
            return False
    elif gap > (PARTIAL_VALUE_DAYS if known_values or value is not None else SIMILAR_TEXT_DAYS):
        return False
    return _evidence_score(event, quote) >= 0.6


def sentiment_rows(items: List[dict]) -> List[dict]:
    """One row per (article, company), oldest article first."""
    rows = []
    seen = set()
    for item in sorted(items, key=_sort_key):
        f = item["finding"]
        key = (item["article_id"], f["ticker"])
        if key in seen:
            continue
        seen.add(key)
        rows.append({"article_id": item["article_id"], "ticker": f["ticker"],
                     "sentiment": f["sentiment"], "quote": f["quote"]})
    return rows
