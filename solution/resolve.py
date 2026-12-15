"""Shared ranking / selection used by both answer() and conflicts()."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace

from extract import PRODUCT_NAMES
from models import Fact, Qual

METRIC_NAMES = {
    "apy": "APY",
    "dividend_rate": "dividend rate",
    "interest_rate": "interest rate",
    "apr": "APR",
    "intro_apr": "intro APR",
    "fee": "fee",
}
KIND_NAMES = {
    "official": "official product/rate page",
    "home": "home page",
    "landing": "marketing landing page",
    "newsroom": "press release",
    "learn": "learning-center article",
    "other": "secondary page",
    "blog": "blog post",
    "document": "PDF/document",
    "archive": "archived page",
    "calculator": "calculator page",
}


def value_key(f: Fact) -> tuple:
    return (round(f.value, 4), round(f.value_hi, 4) if f.value_hi is not None else None)


def support_counts(facts: list[Fact]) -> Counter:
    """How many distinct pages state each (identity, value) within one snapshot."""
    seen = set()
    c: Counter = Counter()
    for f in facts:
        k = (f.snapshot_id, f.identity, value_key(f), f.url)
        if k in seen:
            continue
        seen.add(k)
        c[(f.snapshot_id, f.identity, value_key(f))] += 1
    return c


def rank_key(f: Fact, support: Counter | None = None) -> tuple:
    """Authority first, then the newer stated effective date, then the newer crawl, then
    how many pages agree; among equal pages the rates hub is cited, then the newest fetch.
    Expired facts never reach this point."""
    s = support[(f.snapshot_id, f.identity, value_key(f))] if support else 0
    hub = 1 if re.search(r"^https?://[^/]+/(?:business-)?rates/?(?:[?#].*)?$", f.url) else 0
    return (f.authority, f.effective or "", f.taken_on, s, hub, f.fetched_at or "")


def pick(facts: list[Fact], support: Counter | None = None) -> Fact | None:
    if not facts:
        return None
    if support is None:
        support = support_counts(facts)
    return max(facts, key=lambda f: rank_key(f, support))


def pick_statement(facts: list[Fact]) -> tuple[str, list[Fact]] | None:
    """Point-in-time statements (e.g. a branch count in press-release boilerplate): the most
    recently published statement wins, authority breaks ties on the same date, and undated
    mentions are used only when no dated statement exists."""
    if not facts:
        return None
    dated = [f for f in facts if f.effective]
    pool = dated or facts
    newest = max((f.effective or "") for f in pool)
    top = [f for f in pool if (f.effective or "") == newest]
    best_auth = max(f.authority for f in top)
    top = [f for f in top if f.authority == best_auth]
    value = Counter(f.display for f in top).most_common(1)[0][0]
    return value, [f for f in top if f.display == value]


def slot_key(f: Fact, drop_years=False, drop_balance=False, drop_amount=False) -> tuple:
    q = f.qual
    if drop_years:
        q = replace(q, year_lo=None, year_hi=None)
    if drop_balance:
        q = replace(q, bal_lo=None, bal_hi=None)
    if drop_amount:
        q = replace(q, amt_lo=None, amt_hi=None)
    return (f.product, f.metric, q)


def resolve_slots(facts: list[Fact], **drop) -> dict[tuple, tuple[Fact, list[Fact]]]:
    """Winner per slot plus the facts that disagreed with it."""
    support = support_counts(facts)
    groups: dict[tuple, list[Fact]] = defaultdict(list)
    for f in facts:
        groups[slot_key(f, **drop)].append(f)
    out = {}
    for k, fs in groups.items():
        w = pick(fs, support)
        losers = [f for f in fs if value_key(f) != value_key(w)]
        out[k] = (w, losers)
    return out


def dominant(winners: list[Fact]) -> list[Fact]:
    """Drop winners from pages less authoritative than the best page covering the
    same product/metric/context: a stale landing page must not add its own tiers."""
    best: dict[tuple, int] = {}
    for f in winners:
        k = (f.product, f.metric, f.qual.context, f.qual.segment, f.qual.wrapper)
        best[k] = max(best.get(k, 0), f.authority)
    return [f for f in winners
            if f.authority >= best[(f.product, f.metric, f.qual.context, f.qual.segment, f.qual.wrapper)]]


# ---------------------------------------------------------------------------
# Human-readable descriptions
# ---------------------------------------------------------------------------

def money(v: float) -> str:
    return f"${v:,.2f}".replace(".00", "") if abs(v - round(v)) < 1e-9 else f"${v:,.2f}"


def range_text(lo, hi, unit_money=True) -> str:
    fmt = money if unit_money else (lambda x: str(int(x)))
    if lo in (None, 0, 0.0) and hi is not None:
        return f"up to {fmt(hi)}"
    if hi is None and lo is not None:
        return f"{fmt(lo)} and up"
    if lo is not None and hi is not None:
        return f"{fmt(lo)}–{fmt(hi)}"
    return ""


def years_text(q: Qual) -> str:
    if q.year_lo is None and q.year_hi is not None:
        return f"{q.year_hi} and older model years"
    if q.year_hi is None and q.year_lo is not None:
        return f"{q.year_lo} and newer model years"
    if q.year_lo == q.year_hi:
        return f"{q.year_lo} model year"
    return f"{q.year_lo}–{q.year_hi} model years"


def term_text(m: int | None, product: str) -> str:
    if m is None:
        return ""
    if product in ("mortgage", "mortgage_relief") and m % 12 == 0:
        return f"{m // 12}-year"
    return f"{m}-month"


STATEMENT_TOPICS = {"branch_count": "Number of Dupaco branch locations",
                    "routing_number": "Dupaco routing number"}


def topic(product: str, metric: str, q: Qual) -> str:
    if product in STATEMENT_TOPICS:
        return STATEMENT_TOPICS[product]
    if product == "fee":
        return f"{q.context or 'fee'} amount"
    parts = []
    if q.segment == "business":
        parts.append("business")
    if q.wrapper in ("roth", "traditional"):
        parts.append(q.wrapper.capitalize() + " IRA")
    elif q.wrapper == "ira":
        parts.append("IRA")
    t = term_text(q.term_months, product)
    if t:
        parts.append(t)
    if q.special:
        parts.append("special")
    if q.jumbo:
        parts.append("jumbo")
    if q.purpose:
        parts.append(q.purpose)
    parts.append(PRODUCT_NAMES.get(product, product.replace("_", " ")).lower()
                 if product not in ("platinum_visa", "rewards_visa") else PRODUCT_NAMES[product])
    parts.append(METRIC_NAMES.get(metric, metric))
    extra = []
    if q.has_years:
        extra.append(years_text(q))
    if q.has_balance:
        extra.append("balance " + range_text(q.bal_lo, q.bal_hi))
    if q.has_amount:
        extra.append("loan amount " + range_text(q.amt_lo, q.amt_hi))
    if q.context:
        extra.append(q.context)
    s = " ".join(parts)
    return s + (f" ({'; '.join(extra)})" if extra else "")


def describe_source(f: Fact) -> str:
    path = f.url.split("://", 1)[-1]
    path = path[path.find("/"):] if "/" in path else "/"
    return f"{KIND_NAMES.get(f.page_kind, f.page_kind)} {path} (snapshot {f.snapshot_id})"
