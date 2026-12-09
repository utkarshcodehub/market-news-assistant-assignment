"""Rules-mode extraction: no network, no key, deterministic. Fully explainable line by line.

Input: one article (headline + body) and the company index.
Output: findings for each company's events, with a company-level sentiment and quote:
    {ticker, event_type|None, value|None, cue, sentiment, quote}
where cue is one of report | rumour | denial | correction.

Pipeline for one article
    1. parse HTML into text nodes + tables, split into sentences
    2. drop sentences that try to instruct the reader (prompt injection)  -> never tagged, never quoted
    3. find company mentions per sentence; guard homonyms ("nimbus clouds"); settle shared aliases
    4. give each company its own sentences (pronoun / single-company carry-over)
    5. per company: event type, stance, value, sentiment, quote
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from . import lexicon
from .companies import CompanyIndex
from .textutil import Parsed, Sentence, parse_body, sentences_of, strip_leading_label, words

EVENT_TYPES = ["results", "recall", "order_win", "regulatory", "layoffs", "acquisition", "fire", "other"]
CUES = ["report", "rumour", "denial", "correction"]
SENTIMENTS = ["positive", "negative", "neutral", "mixed"]


@dataclass
class Extraction:
    findings: List[dict] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------------
# step 2: prompt injection
def is_injection(text: str) -> bool:
    return any(p.search(text) for p in lexicon.INJECTION_PATTERNS)


# ---------------------------------------------------------------------------------------------------
# numbers
_NUM = re.compile(r"(?<![A-Za-z0-9_.,])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d)")
_UNIT = re.compile(r"^\s*(crores?|cr\b|lakhs?|lacs?|million|mn\b|billion|bn\b|thousand|k\b|hazaar)", re.I)
_PCT = re.compile(r"^\s*(%|percent|per\s*cent)", re.I)
_TIME_AFTER = re.compile(r"^\s*(days?|weeks?|months?|years?|hours?|quarters?|minutes?|am\b|pm\b|st\b|nd\b|rd\b|th\b)", re.I)
_CURRENCY_BEFORE = re.compile(r"(?:\u20b9|\$|(?<![a-z])(?:rs\.?|inr|usd|us\$))\s*$", re.I)
_EXCLUDE_BEFORE = re.compile(r"(?:\bnot|\bfrom|\bthan|\binstead\s+of|\bearlier|\bpreviously|\bversus|\bvs\.?)\s*$", re.I)
_MULT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9,
         "thousand": 1e3, "k": 1e3, "hazaar": 1e3}


@dataclass
class Num:
    value: float
    kind: str  # money | count | pct


def numbers_in(text: str) -> List[Num]:
    result: List[Num] = []
    for m in _NUM.finditer(text):
        raw = m.group(1)
        value = float(raw.replace(",", ""))
        after, before = text[m.end():m.end() + 20], text[max(0, m.start() - 14):m.start()]
        if _EXCLUDE_BEFORE.search(before):          # "not 12,000", "from 140"  -> the superseded figure
            continue
        if _PCT.match(after):
            result.append(Num(value, "pct"))
            continue
        if _TIME_AFTER.match(after):                # "3 months", "2nd"
            continue
        unit_match = _UNIT.match(after)
        unit = unit_match.group(1).lower() if unit_match else ""
        currency = bool(_CURRENCY_BEFORE.search(before))
        if not unit and "," not in raw and 1900 <= value <= 2100 and "." not in raw:
            continue                                # looks like a year
        if unit in ("crore", "crores", "cr"):
            result.append(Num(value, "money"))      # crore is kept as the unit: "120 crore" -> 120
        elif unit in _MULT:
            result.append(Num(value * _MULT[unit], "money" if currency else "count"))
        else:
            result.append(Num(value, "money" if currency else "count"))
    return result


MONEY_TYPES = {"results", "order_win", "acquisition", "regulatory", "other"}
COUNT_TYPES = {"recall", "layoffs", "order_win"}
_TABLE_HEADER = {
    "money": re.compile(r"crore|revenue|profit|sales|turnover|income|value|worth|amount|loss|order", re.I),
    "count": re.compile(r"units?|vehicles?|employees?|headcount|jobs?|people|staff|workers?|quantity", re.I),
}


def pick_value(event_type: Optional[str], texts: List[str], tables: List[List[List[str]]], sole_company: bool) -> Optional[float]:
    if event_type is None or event_type == "fire":
        return None
    for text in texts:                       # event sentence first, then the company's other sentences
        nums = numbers_in(text)
        if event_type in MONEY_TYPES:
            for n in nums:
                if n.kind == "money":
                    return _tidy(n.value)
        if event_type in COUNT_TYPES:
            for n in nums:
                if n.kind == "count":
                    return _tidy(n.value)
    if sole_company:                         # last resort: a table column such as "Revenue (crore)"
        kind = "count" if event_type in ("recall", "layoffs") else "money"
        for table in tables:
            if len(table) < 2:
                continue
            for col, header in enumerate(table[0]):
                if _TABLE_HEADER[kind].search(header):
                    for row in reversed(table[1:]):   # latest row
                        if col < len(row):
                            nums = numbers_in(row[col])
                            if nums and nums[0].kind != "pct":
                                return _tidy(nums[0].value)
    return None


def _tidy(value: float):
    return int(value) if float(value).is_integer() else round(value, 4)


# ---------------------------------------------------------------------------------------------------
# sentiment
def clause_score(text: str) -> int:
    score = 0
    for table, sign in ((lexicon.POSITIVE, 1), (lexicon.NEGATIVE, -1)):
        for weight, pattern in table:
            for m in pattern.finditer(text):
                prev = re.findall(r"[\w']+", text[:m.start()].lower())[-2:]
                flip = -1 if any(p in lexicon.NEGATORS for p in prev) else 1
                score += sign * weight * flip
    return score


def clauses_of(text: str) -> List[str]:
    return [c for c in lexicon.CONTRAST.split(text) if c and c.strip()]


def sentiment_of(own_texts: List[str], event_type: Optional[str], cue: str) -> Tuple[str, Dict[str, int]]:
    if cue in ("rumour", "denial"):
        return "neutral", {}
    scores = [clause_score(c) for t in own_texts for c in clauses_of(t)]
    prior = lexicon.TYPE_PRIOR.get(event_type or "", 0)
    if prior:
        scores.append(prior)
    positive = any(s >= 1 for s in scores)
    negative = any(s <= -1 for s in scores)
    label = "mixed" if positive and negative else "positive" if positive else "negative" if negative else "neutral"
    return label, {"pos": sum(1 for s in scores if s >= 1), "neg": sum(1 for s in scores if s <= -1)}


# ---------------------------------------------------------------------------------------------------
_REFERS_BACK = re.compile(r"^\s*(?:it|its|the\s+(?:company|firm|group|maker|lender|stock|shares|drugmaker|carmaker)|"
                          r"shares|stock|management|production|the\s+move|this)\b", re.I)


def extract(headline: str, body: str, index: CompanyIndex) -> Extraction:
    parsed: Parsed = parse_body(body)
    flags: List[str] = []

    # step 2: drop instruction-like sentences before anything else looks at them
    body_sents: List[Sentence] = []
    for s in sentences_of(parsed):
        if is_injection(s.text):
            if "injection_removed" not in flags:
                flags.append("injection_removed")
            continue
        body_sents.append(s)
    head_text = headline if headline and not is_injection(headline) else ""
    all_sents: List[Sentence] = ([Sentence(head_text, -1, True)] if head_text else []) + body_sents
    if not body_sents:
        return Extraction([], flags)

    # step 3: mentions
    mentions = [index.find_mentions(s.text) for s in all_sents]
    strong: Set[str] = set()
    for ms in mentions:
        for m in ms:
            if m.kind in ("name", "ticker") and len(m.tickers) == 1:
                strong |= set(m.tickers)
    article_text = " ".join(s.text for s in all_sents)
    body_business = any(lexicon.BUSINESS_CONTEXT.search(s.text) for s in body_sents)

    resolved: List[Set[str]] = []
    last_strong: Optional[str] = None
    for sent, ms in zip(all_sents, mentions):
        tickers: Set[str] = set()
        sent_business = bool(lexicon.STRONG_CONTEXT.search(sent.text))
        distinct = {t for mm in ms for t in mm.tickers}
        for m in ms:
            if len(distinct) > 1 and lexicon.PERIPHERAL.search(sent.text[max(0, m.start - 30):m.start]):
                continue                    # "... beating rival Kovrin Motors": named, but not the subject
            if m.kind in ("name", "ticker") and len(m.tickers) == 1:
                tickers |= set(m.tickers)
                last_strong = next(iter(m.tickers))
                continue
            # alias mention. Guard against homonyms such as the weather word "nimbus".
            cands = set(m.tickers)
            in_article = cands & strong
            # a lower-case use of the alias elsewhere ("nimbus clouds") means it is also an ordinary word here
            common_noun = re.search(r"(?<![\w])%s(?![\w])" % re.escape(m.text.lower()), article_text) is not None
            guard_ok = bool(in_article) or sent_business or (m.exact_case and body_business and not common_noun)
            if not guard_ok:
                continue
            if len(cands) == 1:
                tickers |= cands
                continue
            # shared alias ("Zentara"): settle it with the evidence in this article
            if len(in_article) == 1:
                tickers |= in_article
            elif len(in_article) > 1 and last_strong in in_article:
                tickers.add(last_strong)
            else:
                scores = sorted(((index.sector_score(t, article_text), t) for t in cands), reverse=True)
                if scores[0][0] > 0 and (len(scores) == 1 or scores[0][0] > scores[1][0]):
                    tickers.add(scores[0][1])
                elif "ambiguous_company" not in flags:
                    flags.append("ambiguous_company")
        resolved.append(tickers)

    # step 4: carry-over to sentences without a mention
    article_set: Set[str] = set().union(*resolved) if resolved else set()
    previous: Set[str] = set()
    for i, (sent, tickers) in enumerate(zip(all_sents, resolved)):
        if sent.is_headline:
            continue
        if not tickers:
            if len(article_set) == 1:
                resolved[i] = set(article_set)
            elif previous and _REFERS_BACK.match(sent.text):
                resolved[i] = set(previous)
        if resolved[i]:
            previous = resolved[i]

    head_set = resolved[0] if all_sents[0].is_headline else set()
    findings: List[dict] = []
    for ticker in sorted(article_set):
        own = [s for s, r in zip(all_sents, resolved) if not s.is_headline and ticker in r]
        own_texts = [s.text for s in own]
        headline_only = head_set == {ticker}
        type_texts = own_texts if own_texts else ([head_text] if ticker in head_set else [])
        event_sentences = {}
        for sentence in type_texts:
            for name, pattern in lexicon.EVENT_PATTERNS:
                if pattern.search(sentence):
                    event_sentences.setdefault(name, sentence)
                    break
        if not event_sentences and headline_only and own_texts:
            for name, pattern in lexicon.EVENT_PATTERNS:
                if pattern.search(head_text):
                    event_sentences[name] = head_text
                    break
        if not event_sentences:
            event_sentences[None] = None

        events = []
        tones = set()
        article_texts = own_texts + ([head_text] if headline_only else [])
        for event_type, event_sentence in event_sentences.items():
            if len(event_sentences) == 1:
                cue_text = " ".join(article_texts)
                event_texts = ([event_sentence] if event_sentence else []) + [
                    text for text in own_texts if text != event_sentence]
            else:
                cue_text = event_sentence
                event_texts = [event_sentence]
            cue = ("denial" if lexicon.DENIAL.search(cue_text) else "correction" if lexicon.CORRECTION.search(cue_text)
                   else "rumour" if lexicon.RUMOUR.search(cue_text) else "report")
            value = pick_value(event_type, event_texts, parsed.tables,
                               sole_company=len(article_set) == 1 and len(event_sentences) == 1)
            tone_texts = (own_texts or type_texts) if len(event_sentences) == 1 else event_texts
            tones.add(sentiment_of(tone_texts, event_type, cue)[0])
            events.append({"event_type": event_type, "value": value, "cue": cue, "event_quote": event_sentence})

        sentiment = ("mixed" if "mixed" in tones or {"negative", "positive"} <= tones
                     else "positive" if "positive" in tones else "negative" if "negative" in tones else "neutral")
        quote = pick_quote(own, parsed, next(iter(event_sentences.values())), sentiment, article_set, body_sents)
        if quote is None:
            continue
        for event in events:
            findings.append({"ticker": ticker, "sentiment": sentiment, "quote": quote, **event})
    return Extraction(findings, flags)


def pick_quote(own: List[Sentence], parsed: Parsed, event_sentence: Optional[str], sentiment: str,
               article_set: Set[str], body_sents: List[Sentence]) -> Optional[str]:
    """The sentence that carries the sentiment, copied exactly from ONE text node of the body."""
    candidates = [s for s in own if len(words(s.text)) >= 3]
    if not candidates and len(article_set) == 1:
        candidates = [s for s in body_sents if len(words(s.text)) >= 3]
    if not candidates:
        return None
    def weight(s: Sentence) -> int:
        return sum(abs(clause_score(c)) for c in clauses_of(s.text))
    best = max(candidates, key=lambda s: (weight(s), s.text == event_sentence, -candidates.index(s)))
    if weight(best) == 0:  # nothing emotional: prefer the sentence that states the event
        best = next((s for s in candidates if s.text == event_sentence), candidates[0])
    quote = strip_leading_label(best.text).strip()
    return quote if verify_quote(quote, parsed) else None


def verify_quote(quote: str, parsed: Parsed) -> bool:
    return bool(quote) and any(quote in node for node in parsed.nodes)
