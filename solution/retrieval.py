"""Passage index used when no structured fact answers the question.

Answers are verbatim sentences from one passage, and only when the passage
(with its page title / heading) covers the question's content terms. Plain
keyword overlap is not treated as evidence.
"""
from __future__ import annotations

import math
import re
import zlib
from collections import defaultdict
from dataclasses import dataclass

from models import PageRec
from textutil import content_stems, norm_space, stem, strip_md

SYNONYMS = {
    "cd": ["certif"], "certif": ["cd"], "vto": ["volunt"], "atm": ["atm"], "hsa": ["health"],
    "heloc": ["equity"], "refi": ["refina"], "auto": ["vehicl", "car"], "car": ["auto", "vehicl"],
    "vehicl": ["auto", "car"], "phone": ["call"], "call": ["phone"], "eligib": ["qualif", "join"],
    "app": ["mobil"], "wallet": ["pay"], "branch": ["locat", "office"], "locat": ["branch"],
}
# words that carry no topical content in member questions
GENERIC = {stem(w) for w in (
    "receive received offer offered provide provides give available exist called named "
    "list go going way ways able allowed possible program programs option options service services "
    "anything something someone thing things kind kinds type types new still ever really "
    "last year years month months week weeks day days much many dupaco".split()
)}


@dataclass
class Passage:
    page: int
    text: str
    body: frozenset
    ctx: frozenset
    sents: tuple = ()


@dataclass
class Hit:
    passage: Passage
    coverage: float
    missing: list
    score: float


class SnapshotIndex:
    def __init__(self):
        self.passages: list[Passage] = []
        self.postings: dict[str, list[int]] = defaultdict(list)
        self.df: dict[str, int] = defaultdict(int)
        self.sent_pages: dict[int, int] = defaultdict(int)

    def is_boilerplate(self, p: Passage) -> bool:
        """Mostly made of sentences repeated on many pages (press-release footers,
        disclosures): not evidence for anything page-specific."""
        if not p.sents:
            return False
        repeated = sum(1 for h in p.sents if self.sent_pages.get(h, 0) >= BOILERPLATE_PAGES)
        return repeated * 2 >= len(p.sents)

    def add(self, page_idx: int, page: PageRec) -> None:
        title_stems = set(content_stems(page.title))
        heading = ""
        seen_page: set[str] = set()
        seen_sents: set[int] = set()
        # Merge a trailing validity-only paragraph into the prior block so
        # "…bonus.\n\nOffer ended …" is one passage for retrieval.
        merged_blocks: list[tuple[str, str]] = []  # (heading, text)
        pending: tuple[str, str] | None = None
        for block in _blocks(page.markdown):
            if block.startswith("#"):
                if pending:
                    merged_blocks.append(pending)
                    pending = None
                heading = strip_md(block)
                continue
            text = strip_md(block)
            if len(text) < 25 or text.count("|") > 3:
                continue
            if pending and _looks_like_validity_only(text):
                merged_blocks.append((pending[0], pending[1] + " " + text))
                pending = None
                continue
            if pending:
                merged_blocks.append(pending)
            pending = (heading, text)
        if pending:
            merged_blocks.append(pending)
        for heading, text in merged_blocks:
            for chunk in _chunks(text):
                body = frozenset(content_stems(chunk))
                if not body:
                    continue
                ctx = frozenset(title_stems | set(content_stems(heading)))
                sents = tuple(_sent_hash(s) for s in SENT_SPLIT.split(chunk) if len(s) > 20)
                for h in sents:
                    if h not in seen_sents:
                        seen_sents.add(h)
                        self.sent_pages[h] += 1
                pid = len(self.passages)
                self.passages.append(Passage(page_idx, chunk, body, ctx, sents))
                for s in body | ctx:
                    self.postings[s].append(pid)
                    if s not in seen_page:
                        seen_page.add(s)
                        self.df[s] += 1

    def idf(self, s: str, n_pages: int) -> float:
        return math.log(1 + n_pages / (1 + self.df.get(s, 0)))


BOILERPLATE_PAGES = 5


def _looks_like_validity_only(text: str) -> bool:
    """Short paragraph that mainly states offer effective/expiry timing."""
    t = (text or "").strip()
    if len(t) > 180:
        return False
    return bool(re.search(
        r"\b(?:offer|promotion|promo|special)?\s*"
        r"(?:ended|ends|expired|expires|expiring|valid\s+(?:through|thru|until)|"
        r"good\s+(?:through|thru|until)|available\s+(?:through|thru|until)|"
        r"starting|beginning|begins|starts|effective)\b",
        t, re.I,
    )) and not re.search(r"\b(?:bonus|reward|get a|take out)\b|\$\s?\d{2,}", t, re.I)


def _sent_hash(s: str) -> int:
    return zlib.crc32(re.sub(r"[^a-z]+", " ", s.lower()).strip().encode())


def _blocks(md: str) -> list[str]:
    out = []
    for raw in re.split(r"\n\s*\n", md or ""):
        b = raw.strip()
        if not b:
            continue
        lines = b.splitlines()
        if lines[0].lstrip().startswith("#") and len(lines) > 1:
            out.append(lines[0])
            b = "\n".join(lines[1:])
        out.append(b)
    return out


SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")


def _chunks(text: str, limit: int = 700) -> list[str]:
    if len(text) <= limit:
        return [text]
    sents = SENT_SPLIT.split(text)
    out, cur = [], ""
    for s in sents:
        if cur and len(cur) + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def query_terms(stems: list[str]) -> list[str]:
    return [s for s in stems if s not in GENERIC and len(s) > 1]


def search(index: SnapshotIndex, pages: list[PageRec], terms: list[str], n_pages: int,
           min_authority: int = 2) -> list[Hit]:
    if not terms:
        return []
    idf = {t: index.idf(t, n_pages) for t in terms}
    alts = {t: [t] + SYNONYMS.get(t, []) for t in terms}
    cand: dict[int, None] = {}
    for t in sorted(terms, key=lambda x: -idf[x])[:3]:
        for a in alts[t]:
            for pid in index.postings.get(a, ()):
                cand[pid] = None
    total = sum(idf.values()) or 1.0
    hits = []
    for pid in cand:
        p = index.passages[pid]
        page = pages[p.page]
        if page.authority < min_authority:
            continue
        matched, missing, body_hit = 0.0, [], 0.0
        for t in terms:
            if any(a in p.body for a in alts[t]):
                matched += idf[t]
                body_hit += idf[t]
            elif any(a in p.ctx for a in alts[t]):
                matched += idf[t]
            else:
                missing.append(t)
        cov = matched / total
        if body_hit < 0.4 * total:
            continue
        score = cov * 10 + page.authority * 0.15 + (body_hit / total)
        hits.append(Hit(p, cov, missing, score))
    hits.sort(key=lambda h: -h.score)
    return hits


def passes_strict(hit: Hit, terms: list[str], needs_number: bool) -> bool:
    n = len(terms)
    if n == 0:
        return False
    allowed_missing = 0 if n <= 2 else (1 if n <= 5 else 2)
    if len(hit.missing) > allowed_missing or hit.coverage < (1.0 if n <= 2 else 0.75):
        return False
    if needs_number and not re.search(r"\d", hit.passage.text):
        return False
    return True


def best_sentences(text: str, terms: list[str], limit: int = 420) -> str:
    sents = [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]
    if len(text) <= limit or len(sents) <= 1:
        return norm_space(text)
    scored = []
    for i, s in enumerate(sents):
        st = set(content_stems(s))
        scored.append((sum(1 for t in terms if t in st or any(a in st for a in SYNONYMS.get(t, []))), -i, s))
    scored.sort(reverse=True)
    chosen = []
    for _, neg_i, s in scored:
        if sum(len(c[1]) for c in chosen) + len(s) > limit and chosen:
            break
        chosen.append((-neg_i, s))
    chosen.sort()
    return norm_space(" ".join(s for _, s in chosen))
