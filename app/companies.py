"""Company names -> mentions. Built from whatever companies the feed gives us (nothing is hard-coded).

Two kinds of use:
  * rules extraction: find where an article mentions a company (find_mentions)
  * chat: find which company a user means, tolerating typos (resolve_in_chat)
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

from . import lexicon


@dataclass(frozen=True)
class Company:
    ticker: str
    name: str
    aliases: Tuple[str, ...] = ()


@dataclass
class Mention:
    start: int
    end: int
    text: str
    tickers: FrozenSet[str]   # more than one ticker = ambiguous alias ("Zentara")
    kind: str                 # "name" | "ticker" | "alias"
    exact_case: bool          # written exactly like the registered spelling?


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def _surface_regex(surface: str, case_sensitive: bool) -> "re.Pattern[str]":
    parts = [re.escape(p) for p in _norm_ws(surface).split(" ")]
    pattern = r"(?<![\w])" + r"[\s\-]+".join(parts) + r"(?![\w])"
    return re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)


class CompanyIndex:
    def __init__(self, companies: Iterable[Company]):
        self.companies: Dict[str, Company] = {c.ticker: c for c in companies}
        # surface form -> (kind, tickers). Identical surfaces from different companies share one entry.
        surfaces: Dict[Tuple[str, str], Set[str]] = {}
        for c in self.companies.values():
            surfaces.setdefault(("name", _norm_ws(c.name).lower()), set()).add(c.ticker)
            for alias in c.aliases:
                if len(alias.strip()) >= 3:
                    surfaces.setdefault(("alias", _norm_ws(alias).lower()), set()).add(c.ticker)
            surfaces.setdefault(("ticker", c.ticker), set()).add(c.ticker)
        self._surfaces: List[Tuple[str, str, FrozenSet[str], "re.Pattern[str]"]] = []
        for (kind, surface), tickers in surfaces.items():
            self._surfaces.append((kind, surface, frozenset(tickers), _surface_regex(surface, kind == "ticker")))
        # words that tell same-alias companies apart: the part of the name that is not the alias
        self.distinguishers: Dict[str, List[str]] = {}
        for c in self.companies.values():
            alias_words = {w for a in c.aliases for w in re.findall(r"\w+", a.lower())}
            words = [w for w in re.findall(r"\w+", c.name.lower())
                     if w not in alias_words and w not in lexicon.GENERIC_NAME_WORDS]
            self.distinguishers[c.ticker] = words

    # ---- article side ------------------------------------------------------------------------------
    def find_mentions(self, text: str) -> List[Mention]:
        found: List[Mention] = []
        for kind, surface, tickers, pattern in self._surfaces:
            for m in pattern.finditer(text):
                registered = next(iter(tickers))
                spelled = self._registered_spelling(kind, surface, registered)
                found.append(Mention(m.start(), m.end(), m.group(0), tickers, kind, m.group(0) == spelled))
        # longest match wins: "Zentara Foods" swallows the "Zentara" inside it
        found.sort(key=lambda x: (-(x.end - x.start), x.start))
        chosen: List[Mention] = []
        for mention in found:
            if all(mention.end <= c.start or mention.start >= c.end for c in chosen):
                chosen.append(mention)
        return sorted(chosen, key=lambda x: x.start)

    def _registered_spelling(self, kind: str, surface: str, ticker: str) -> str:
        company = self.companies[ticker]
        if kind == "name":
            return _norm_ws(company.name)
        if kind == "ticker":
            return ticker
        for alias in company.aliases:
            if _norm_ws(alias).lower() == surface:
                return _norm_ws(alias)
        return surface

    def sector_score(self, ticker: str, text: str) -> int:
        """How many words in `text` belong to this company's sector (from its distinguishing name word)."""
        vocab: Set[str] = set()
        for word in self.distinguishers.get(ticker, []):
            vocab.update(lexicon.SECTOR_WORDS.get(word, "").split())
            vocab.add(word.rstrip("s"))
        if not vocab:
            return 0
        tokens = re.findall(r"[a-z]+", text.lower())
        return sum(1 for t in tokens if t in vocab or t.rstrip("s") in vocab)

    # ---- chat side ---------------------------------------------------------------------------------
    def _name_tokens(self) -> Dict[str, Set[str]]:
        """token -> tickers it points to (alias words and the first word of each name)."""
        table: Dict[str, Set[str]] = {}
        for c in self.companies.values():
            toks = set()
            for alias in c.aliases:
                toks.update(re.findall(r"\w+", alias.lower()))
            first = re.findall(r"\w+", c.name.lower())
            if first:
                toks.add(first[0])
            for t in toks:
                if len(t) >= 3 and t not in lexicon.GENERIC_NAME_WORDS:
                    table.setdefault(t, set()).add(c.ticker)
        return table

    def resolve_in_chat(self, message: str) -> "ChatResolution":
        """Find the companies a chat message talks about.

        Order of evidence: full name / ticker (exact) -> alias (maybe ambiguous) -> typo-tolerant match.
        """
        resolved: List[str] = []
        ambiguous: List[List[str]] = []
        spans: List[Tuple[int, int]] = []
        for m in self.find_mentions(message):
            spans.append((m.start, m.end))
            if len(m.tickers) == 1:
                t = next(iter(m.tickers))
                if t not in resolved:
                    resolved.append(t)
            else:
                ambiguous.append(sorted(m.tickers))
        # a distinguishing word right next to an ambiguous alias settles it: "zentara foods"/"foods zentara"
        lowered = message.lower()
        still_ambiguous: List[List[str]] = []
        for group in ambiguous:
            hit = [t for t in group if any(re.search(r"\b%s\b" % re.escape(w), lowered)
                                           for w in self.distinguishers.get(t, []))]
            if len(hit) == 1:
                if hit[0] not in resolved:
                    resolved.append(hit[0])
            else:
                still_ambiguous.append(group)
        # typo tolerance on tokens not already explained by an exact mention
        fuzzy_used = False
        table = self._name_tokens()
        for m in re.finditer(r"[^\W_]+", message):
            if any(s <= m.start() < e for s, e in spans):
                continue
            token = m.group(0).lower()
            if len(token) < 5 or token in table:
                continue
            close = difflib.get_close_matches(token, list(table), n=1, cutoff=0.84)
            if close and close[0][0] == token[0]:
                tickers = sorted(table[close[0]])
                fuzzy_used = True
                if len(tickers) == 1:
                    if tickers[0] not in resolved:
                        resolved.append(tickers[0])
                else:
                    still_ambiguous.append(tickers)
        # exact alias tokens that were matched only through the table (e.g. lower-case "kovrin") are already
        # covered by find_mentions (case-insensitive), so nothing more to do here.
        return ChatResolution(resolved, still_ambiguous, fuzzy_used)


@dataclass
class ChatResolution:
    tickers: List[str]
    ambiguous: List[List[str]]
    fuzzy: bool

    @property
    def explicit(self) -> bool:
        return bool(self.tickers or self.ambiguous)


def companies_from_rows(rows) -> List[Company]:
    import json
    result = []
    for r in rows:
        try:
            aliases = tuple(json.loads(r["aliases"]))
        except (ValueError, TypeError):
            aliases = ()
        result.append(Company(r["ticker"], r["name"], aliases))
    return result
