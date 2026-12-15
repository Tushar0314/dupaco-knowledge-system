"""Rate / APY / APR questions answered from structured facts."""
from __future__ import annotations

import re
from collections import OrderedDict

from extract import CARD_PRODUCTS, DEPOSIT_PRODUCTS, LOAN_PRODUCTS, PRODUCT_NAMES
from models import Fact
from questions import FAMILIES, Query
from resolve import METRIC_NAMES, describe_source, dominant, money, resolve_slots, value_key

MAX_ROWS = 24
METRIC_ORDER = ["interest_rate", "dividend_rate", "apy", "apr", "intro_apr"]


class Refusal(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def target_products(q: Query) -> list[str]:
    if q.product:
        if q.product == "certificate" and q.wrapper:
            return ["certificate"]
        return [q.product]
    if q.family == "savings":
        return ["share_savings"] if not (q.check_value is not None or q.list_request or q.superlative) else FAMILIES["savings"]
    if q.family:
        return FAMILIES[q.family]
    return []


def _norm_name(products: list[str]) -> str:
    if len(products) == 1:
        return PRODUCT_NAMES.get(products[0], products[0].replace("_", " "))
    return "that product"


def _in_range(x: float, lo, hi) -> bool:
    x = round(x, 2)
    return (lo is None or x >= round(lo, 2) - 1e-9) and (hi is None or x <= round(hi, 2) + 1e-9)


def _overlap(a_lo, a_hi, b_lo, b_hi) -> bool:
    a_lo = 0.0 if a_lo is None else a_lo
    b_lo = 0.0 if b_lo is None else b_lo
    a_hi = float("inf") if a_hi is None else a_hi
    b_hi = float("inf") if b_hi is None else b_hi
    return a_lo <= b_hi and b_lo <= a_hi


def filter_facts(q: Query, facts: list[Fact], products: list[str]) -> list[Fact]:
    name = _norm_name(products)
    fs = [f for f in facts if f.product in products]
    if not fs:
        raise Refusal(f"the website doesn't publish a rate for {_describe_request(q, name)}")
    if q.product is None and q.family:
        fs = _drop_generic(fs, q.family)

    # personal vs business
    if q.segment:
        fs = [f for f in fs if f.qual.segment == q.segment]
    else:
        personal = [f for f in fs if f.qual.segment == "personal"]
        if personal:
            if q.product is None and q.family:
                fs = personal + _distinct_business(personal, [f for f in fs if f.qual.segment == "business"])
            else:
                fs = personal
    if not fs:
        raise Refusal(f"the website doesn't publish a business rate for {name}")

    # IRA wrapper
    if q.wrapper == "ira":
        fs = [f for f in fs if f.qual.wrapper]
    elif q.wrapper:
        fs = [f for f in fs if f.qual.wrapper in (q.wrapper, "ira")]
    else:
        plain = [f for f in fs if not f.qual.wrapper]
        fs = plain or fs
    if not fs:
        raise Refusal(f"the website doesn't publish that IRA rate")

    # mortgage specifics
    if q.arm:
        fs = [f for f in fs if re.search(r"adjustable|\barm\b|\d\s*/\s*\d", f.detail + " " + f.label, re.I)]
        if not fs:
            raise Refusal("the website doesn't publish an adjustable-rate mortgage rate")
    if q.purpose:
        # Do not silently accept purpose-less rows when the member named purchase/refi.
        matched = [f for f in fs if f.qual.purpose == q.purpose]
        if matched:
            fs = matched
        else:
            raise Refusal(f"the website doesn't publish a {q.purpose} rate for {name}")
    if any(f.qual.context and "equity" in f.qual.context for f in fs):
        if q.home_equity:
            fs = [f for f in fs if f.qual.context and "equity" in f.qual.context] or fs
        else:
            fs = [f for f in fs if not (f.qual.context and "equity" in f.qual.context)]

    # term
    if q.term_months is not None and any(f.qual.term_months is not None for f in fs):
        fs = [f for f in fs if f.qual.term_months == q.term_months]
        if not fs:
            raise Refusal(f"the website doesn't publish a rate for {_describe_request(q, name)}")

    # jumbo / special
    if q.jumbo is True:
        fs = [f for f in fs if f.qual.jumbo]
    elif q.jumbo is False:
        fs = [f for f in fs if not f.qual.jumbo]
    if not fs:
        raise Refusal(f"the website doesn't publish a rate for {_describe_request(q, name)}")
    if q.special:
        fs = [f for f in fs if f.qual.special]
        if not fs:
            raise Refusal(f"the website doesn't publish a rate for {_describe_request(q, name)}")

    # model year
    if q.model_year is not None and any(f.qual.has_years for f in fs):
        y = q.model_year
        fs = [f for f in fs if f.qual.has_years and _in_range(y, f.qual.year_lo, f.qual.year_hi)]
        if not fs:
            raise Refusal(f"the website doesn't publish a rate for a {y} model-year vehicle")

    # balance tiers
    if q.balance is not None and any(f.qual.has_balance for f in fs):
        kept = [f for f in fs if not f.qual.has_balance or _in_range(q.balance, f.qual.bal_lo, f.qual.bal_hi)]
        if not any(f.qual.has_balance for f in kept):
            raise Refusal(f"none of the published {name} balance tiers covers that balance")
        fs = kept
    if q.balance_range is not None and any(f.qual.has_balance for f in fs):
        lo, hi = q.balance_range
        fs = [f for f in fs if not f.qual.has_balance or _overlap(lo, hi, f.qual.bal_lo, f.qual.bal_hi)]
        if not fs:
            raise Refusal(f"none of the published {name} balance tiers covers that range")

    # loan amount tiers
    if q.amount is not None and any(f.qual.has_amount for f in fs):
        tiered_terms = {f.qual.term_months for f in fs if f.qual.has_amount}
        kept = []
        for f in fs:
            if f.qual.has_amount:
                if _in_range(q.amount, f.qual.amt_lo, f.qual.amt_hi):
                    kept.append(f)
            elif f.qual.term_months not in tiered_terms:
                kept.append(f)
        if not kept:
            raise Refusal(f"none of the published {name} loan-amount tiers covers {money(q.amount)}")
        fs = kept
    return fs


def _drop_generic(facts: list[Fact], family: str) -> list[Fact]:
    """A table titled only with the family name ("Checking") is a copy of a specific
    product's table when that product's page is at least as authoritative: drop it if it is
    less authoritative, or if it merely mirrors the specific product's tiers."""
    keep = []
    for f in facts:
        if f.product != family:
            keep.append(f)
            continue
        peers = [o for o in facts if o.product != family and o.qual.segment == f.qual.segment
                 and o.snapshot_id == f.snapshot_id]
        top = max((o.authority for o in peers), default=0)
        if f.authority > top or (f.authority == top and not _mirrors(f, peers, family)):
            keep.append(f)
    return keep


def _mirrors(f: Fact, others: list[Fact], family: str) -> bool:
    key = (f.metric, f.qual.bal_lo, f.qual.bal_hi, f.qual.term_months, value_key(f))
    return any(o.product != family and (o.metric, o.qual.bal_lo, o.qual.bal_hi, o.qual.term_months, value_key(o)) == key
               for o in others)


def _distinct_business(personal: list[Fact], business: list[Fact]) -> list[Fact]:
    """Business rows that are not just copies of a personal row (same tier, same value)."""
    seen = {(f.product, f.metric, f.qual.term_months, f.qual.jumbo, f.qual.bal_lo, f.qual.bal_hi, value_key(f))
            for f in personal}
    return [f for f in business
            if (f.product, f.metric, f.qual.term_months, f.qual.jumbo, f.qual.bal_lo, f.qual.bal_hi, value_key(f)) not in seen]


def _describe_request(q: Query, name: str) -> str:
    parts = []
    if q.term_months:
        parts.append(f"{q.term_months // 12}-year" if q.product == "mortgage" and q.term_months % 12 == 0 else f"{q.term_months}-month")
    if q.jumbo:
        parts.append("jumbo")
    if q.special:
        parts.append("special")
    if q.segment == "business":
        parts.append("business")
    if q.wrapper in ("roth", "traditional"):
        parts.append(q.wrapper.capitalize() + " IRA")
    elif q.wrapper == "ira":
        parts.append("IRA")
    parts.append(name.lower() if name != "that product" else "that product")
    return "a " + " ".join(parts)


def choose_metrics(q: Query, fs: list[Fact]) -> tuple[list[Fact], str | None]:
    exclude = set(getattr(q, "exclude_metrics", None) or ())
    if exclude:
        fs = [f for f in fs if f.metric not in exclude]
    available = {f.metric for f in fs}
    note = None
    wanted = set(q.metrics) - exclude
    if not wanted and q.generic_interest:
        if any(f.product in DEPOSIT_PRODUCTS for f in fs):
            wanted = {"dividend_rate", "apy"} - exclude
        elif "interest_rate" in available and "interest_rate" not in exclude:
            wanted = {"interest_rate"}
    if wanted:
        hit = [f for f in fs if f.metric in wanted]
        if hit:
            return hit, None
        names = ", ".join(METRIC_NAMES[m] for m in METRIC_ORDER if m in available)
        note = f"The site quotes this product as {names}, not {', '.join(METRIC_NAMES.get(m, m) for m in sorted(wanted))}."
    return fs, note


def answer_rate(q: Query, view) -> dict:
    products = target_products(q)
    if not products:
        raise Refusal("the website doesn't publish a rate for that product")

    if q.check_value is not None and (q.family or q.product):
        return _answer_check_value(q, view, products)

    fs = filter_facts(q, view.facts, products)
    fs, metric_note = choose_metrics(q, fs)

    drop = dict(drop_years=q.model_year is not None, drop_balance=q.balance is not None,
                drop_amount=q.amount is not None)
    slots = resolve_slots(fs, **drop)
    winners = dominant([w for w, _ in slots.values()])
    if q.superlative:
        winners = _superlative(q, winners)
    if not winners:
        raise Refusal("the website doesn't publish that rate")

    rows = _rows(winners)
    if len(rows) > MAX_ROWS:
        names = sorted({PRODUCT_NAMES.get(f.product, f.product) for f in winners})
        return {
            "text": "Rates on the site vary by product, term and tier. Which one do you mean: "
                    + ", ".join(names) + "?",
            "facts": [], "confident": False, "note": None,
        }
    lines = [_row_line(r) for r in rows.values()]
    if len(lines) == 1:
        text = lines[0] + "."
    else:
        text = "; ".join(lines) + "."
        clar = _clarify(q, winners)
        if clar:
            text += " " + clar
    if metric_note:
        text = metric_note + " " + text
    losers = [l for k, (w, ls) in slots.items() if w in winners for l in ls]
    note = _loser_note(winners, losers)
    return {"text": text, "facts": [f for r in rows.values() for f in r.values()], "confident": True, "note": note}


def _superlative(q: Query, winners: list[Fact]) -> list[Fact]:
    primary = None
    for m in ("apy", "apr", "interest_rate", "dividend_rate", "intro_apr"):
        if any(f.metric == m for f in winners):
            primary = m
            break
    cands = [f for f in winners if f.metric == primary]
    if not cands:
        return winners
    best_val = (max if q.superlative == "highest" else min)(f.value for f in cands)
    best = [f for f in cands if abs(f.value - best_val) < 1e-9]
    keys = {(f.product, f.qual) for f in best}
    return [f for f in winners if (f.product, f.qual) in keys]


def _rows(winners: list[Fact]) -> "OrderedDict[tuple, dict[str, Fact]]":
    def sort_key(f: Fact):
        q = f.qual
        return (
            f.product, q.segment != "personal", q.wrapper or "", q.purpose or "", not q.special,
            -(q.term_months or 0) if f.product in ("mortgage",) else (q.term_months or 0),
            q.year_lo is None, -(q.year_lo or 0),
            q.amt_hi if q.amt_hi is not None else float("inf"),
            -(q.bal_lo or 0), q.jumbo, q.context or "",
        )
    rows: "OrderedDict[tuple, dict[str, Fact]]" = OrderedDict()
    for f in sorted(winners, key=sort_key):
        rows.setdefault((f.product, f.qual), {})[f.metric] = f
    return rows


def _row_line(metrics: dict[str, Fact]) -> str:
    any_f = next(iter(metrics.values()))
    head = any_f.detail or PRODUCT_NAMES.get(any_f.product, any_f.product)
    if any_f.qual.context and any_f.qual.context not in head.lower():
        head += f" ({any_f.qual.context})"
    vals = []
    for m in METRIC_ORDER:
        if m in metrics:
            vals.append(f"{metrics[m].display} {METRIC_NAMES[m]}")
    for m, f in metrics.items():
        if m not in METRIC_ORDER:
            vals.append(f"{f.display} {METRIC_NAMES.get(m, m)}")
    return f"{head}: " + " / ".join(vals)


def _clarify(q: Query, winners: list[Fact]) -> str | None:
    varying = []
    def varies(attr):
        return len({getattr(f.qual, attr) for f in winners}) > 1
    if q.term_months is None and varies("term_months"):
        varying.append("term")
    if q.jumbo is None and varies("jumbo"):
        varying.append("standard vs. jumbo")
    if q.purpose is None and varies("purpose"):
        varying.append("purchase vs. refinance")
    if q.amount is None and (varies("amt_hi") or varies("amt_lo")):
        varying.append("loan amount")
    if q.balance is None and q.balance_range is None and (varies("bal_lo") or varies("bal_hi")):
        varying.append("balance")
    if q.model_year is None and (varies("year_lo") or varies("year_hi")):
        varying.append("model year")
    if not varying:
        return None
    return "These differ by " + ", ".join(varying) + "; tell me yours and I'll give the single rate that applies."


def _loser_note(winners: list[Fact], losers: list[Fact]) -> str | None:
    if not losers:
        return None
    parts = []
    for l in sorted(losers, key=lambda f: -f.authority)[:4]:
        parts.append(f"{l.display} on the {describe_source(l)}")
    return ("Other pages disagree (" + "; ".join(parts) + "); the value from the most authoritative, "
            "most recently effective page was used.")


def _answer_check_value(q: Query, view, products: list[str]) -> dict:
    target = q.check_value
    scope = filter_facts(q, view.facts, products)
    scope, _ = choose_metrics(q, scope)
    slots = resolve_slots(scope)
    winners = dominant([w for w, _ in slots.values()])
    hits = [f for f in winners if abs(f.value - target) < 1e-9 or (f.value_hi and f.value <= target <= f.value_hi)]
    primary_products = [p for p in products if any(f.product == p for f in winners)]
    lead = []
    facts = []
    main = primary_products[0] if primary_products else None
    if q.family == "savings" and "share_savings" in primary_products:
        main = "share_savings"
    if main:
        mf = [f for f in winners if f.product == main and f.metric in (q.metrics or {f.metric})]
        if mf:
            top = max(mf, key=lambda f: f.value)
            low = min(mf, key=lambda f: f.value)
            name = PRODUCT_NAMES.get(main, main)
            if abs(top.value - low.value) > 1e-9:
                lead.append(f"{name} pays {low.display}–{top.display} {METRIC_NAMES[top.metric]}, "
                            f"topping out at {top.display} ({top.detail})")
            else:
                lead.append(f"{name} pays {top.display} {METRIC_NAMES[top.metric]}")
            facts.append(top)
    other = [f for f in hits if f.product != main]
    own = [f for f in hits if f.product == main]
    if own:
        text = "Yes. " + "; ".join(f"{f.detail}: {f.display} {METRIC_NAMES[f.metric]}" for f in own) + "."
        facts = own + facts
    elif other:
        text = (lead[0] + ", so no tier of it pays that rate. " if lead else "") + \
            "Among other accounts: " + "; ".join(f"{f.detail}: {f.display} {METRIC_NAMES[f.metric]}" for f in other) + "."
        facts += other
    else:
        text = (lead[0] + ". " if lead else "") + "No published tier pays that rate."
    return {"text": text, "facts": facts, "confident": True, "note": None}
