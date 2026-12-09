"""Turn an article body (plain text or HTML) into clean text nodes, tables and sentences.

Why "nodes": a quote must be copied from the body with tags removed and entities decoded. If we only
ever quote text that lives inside ONE node (one paragraph / table cell / plain-text body), the quote is
guaranteed to be a substring of the cleaned body, however the grader joins the pieces.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import List

BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "table", "thead", "tbody", "tfoot",
              "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "blockquote", "pre", "hr", "caption"}
SKIP_TAGS = {"script", "style", "head", "noscript", "template"}  # their text is never article content


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)  # &amp; -> &, &#8377; -> the rupee sign, etc.
        self.nodes: List[str] = []
        self.tables: List[List[List[str]]] = []
        self._buf: List[str] = []
        self._skip = 0
        self._table = None
        self._row = None
        self._cell_start = 0

    def _flush(self) -> None:
        text = "".join(self._buf)
        self._buf = []
        if text.strip():
            self.nodes.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self._skip += 1
            return
        if tag in BLOCK_TAGS:
            self._flush()
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell_start = len(self.nodes)

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if tag in BLOCK_TAGS:
            self._flush()
        if tag in ("td", "th") and self._row is not None:
            self._row.append(" ".join(n.strip() for n in self.nodes[self._cell_start:]))
        elif tag == "tr" and self._table is not None and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if not self._skip:
            self._buf.append(data)  # comments are ignored by HTMLParser, so hidden comments are never read

    def close(self):
        super().close()
        self._flush()


@dataclass
class Parsed:
    nodes: List[str] = field(default_factory=list)            # each is quotable as a whole
    tables: List[List[List[str]]] = field(default_factory=list)  # rows of cell texts


def parse_body(body: str) -> Parsed:
    if "<" not in body and "&" not in body:
        chunks = [c for c in re.split(r"\n\s*\n", body) if c.strip()]
        return Parsed(nodes=chunks or [body])
    parser = _Parser()
    parser.feed(body)
    parser.close()
    return Parsed(nodes=parser.nodes, tables=parser.tables)


# ---- sentences -----------------------------------------------------------------------------------
_ABBREVIATIONS = {"ltd", "inc", "corp", "co", "pvt", "rs", "no", "st", "mr", "mrs", "ms", "dr", "vs", "approx",
                  "est", "cr", "jr", "sr", "mt", "etc", "e.g", "i.e", "u.s", "u.k"}
_TERMINATOR = re.compile(r"[.!?\u0964]+[\"'\u201d\u2019)\]]*(\s+|$)")


@dataclass
class Sentence:
    text: str
    node: int            # index of the node it came from, -1 for the headline
    is_headline: bool = False


def split_sentences(node_text: str, node_index: int) -> List[Sentence]:
    out: List[Sentence] = []
    for line in node_text.split("\n"):
        start = 0
        for match in _TERMINATOR.finditer(line):
            before = line[start:match.start()].rstrip()
            last_word = re.findall(r"[A-Za-z.]+$", before)
            last = last_word[0].lower().rstrip(".") if last_word else ""
            if last in _ABBREVIATIONS or (len(last) == 1 and last.isalpha() and before[-1:].isupper()):
                continue  # "Ltd. announced" is not a sentence break
            piece = line[start:match.end()].strip()
            if piece:
                out.append(Sentence(piece, node_index))
            start = match.end()
        tail = line[start:].strip()
        if tail:
            out.append(Sentence(tail, node_index))
    return out


def sentences_of(parsed: Parsed) -> List[Sentence]:
    result: List[Sentence] = []
    for index, node in enumerate(parsed.nodes):
        result.extend(split_sentences(node, index))
    return result


_LEADING_TAG = re.compile(r"^\s*[\(\[][^)\]]{1,30}[\)\]]\s*")


def strip_leading_label(text: str) -> str:
    """'(Syndicated) Foo reported...' -> 'Foo reported...'. Still an exact substring of the body."""
    stripped = _LEADING_TAG.sub("", text, count=1)
    return stripped if stripped.strip() else text


def words(text: str) -> List[str]:
    return re.findall(r"[^\W_]+(?:['\u2019][^\W_]+)?", text.lower())
