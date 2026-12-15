"""Contradictions across and within snapshots, resolved with the same rules as answer()."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from models import Conflict, Fact, Source
from resolve import (
    KIND_NAMES,
    describe_source,
    pick,
    pick_statement,
    support_counts,
    topic,
    value_key,
)

# facts that are descriptive rather than a single comparable value
SKIP_PRODUCTS = {"hours", "address", "closure"}
STATEMENT_PRODUCTS = {"branch_count"}


def _years_overlap(a: Fact, b_lo, b_hi) -> int:
    lo1 = a.qual.year_lo if a.qual.year_lo is not None else -10_000
    hi1 = a.qual.year_hi if a.qual.year_hi is not None else 10_000
    lo2 = b_lo if b_lo is not None else -10_000
    hi2 = b_hi if b_hi is not None else 10_000
    return max(0, min(hi1, hi2) - max(lo1, lo2) + 1)


def _clusters(all_facts: list[Fact], latest) -> list[list[Fact]]:
    groups: dict[tuple, list[Fact]] = defaultdict(list)
    for f in all_facts:
        groups[(f.product, f.metric, f.qual.without_years())].append(f)
    out = []
    latest_ids = {id(f) for f in latest.facts} if latest else set()
    for fs in groups.values():
        if not any(f.qual.has_years for f in fs):
            out.append(fs)
            continue
        # anchor on the bands the current authoritative page uses; older or stale
        # bands are compared with the current band they overlap most
        cur = [f for f in fs if id(f) in latest_ids]
        top = max((f.authority for f in cur), default=None)
        anchors = sorted({(f.qual.year_lo, f.qual.year_hi) for f in cur if f.authority == top}, key=str)
        if not anchors:
            newest = max(f.taken_on for f in fs)
            pool = [f for f in fs if f.taken_on == newest]
            top = max(f.authority for f in pool)
            anchors = sorted({(f.qual.year_lo, f.qual.year_hi) for f in pool if f.authority == top}, key=str)
        buckets: dict[tuple, list[Fact]] = defaultdict(list)
        for f in fs:
            best = max(anchors, key=lambda a: (_years_overlap(f, *a), -abs((a[0] or 0) - (f.qual.year_lo or 0))))
            key = best if _years_overlap(f, *best) else (f.qual.year_lo, f.qual.year_hi)
            buckets[key].append(f)
        out.extend(buckets.values())
    return out


def build_conflicts(kb) -> list[Conflict]:
    latest = kb.latest_view
    if latest is None:
        return []
    all_facts = [f for sid in kb.facts for f in kb.facts[sid] if f.product not in SKIP_PRODUCTS]
    latest_support = support_counts(latest.facts)
    results = []
    for cluster in _clusters(all_facts, latest):
        if len({value_key(f) for f in cluster}) < 2:
            continue
        results.append(_conflict(cluster, latest, latest_support))
    results = _merge_mirrors(results)
    results.sort(key=lambda r: r[0].topic)
    return [c for c, _ in results]


def _conflict(cluster: list[Fact], latest, latest_support) -> tuple[Conflict, tuple]:
    rep = max(cluster, key=lambda f: (f.snapshot_id == latest.snapshot_id, f.authority))
    in_latest = [f for f in cluster if f.snapshot_id == latest.snapshot_id]
    valid_now = [f for f in in_latest if f.valid_on(latest.ref)]

    if rep.product in STATEMENT_PRODUCTS:
        picked = pick_statement(valid_now)
        winner = picked[1][0] if picked else None
    else:
        winner = pick(valid_now, latest_support) if valid_now else None

    by_value: dict[tuple, list[Fact]] = defaultdict(list)
    for f in cluster:
        by_value[value_key(f)].append(f)

    def best_of(fs):
        return max(fs, key=lambda f: (f.taken_on, f.authority, f.fetched_at))

    order = sorted(by_value, key=lambda k: max(f.taken_on for f in by_value[k]), reverse=True)
    order.sort(key=lambda k: 0 if winner and k == value_key(winner) else 1)
    values, sources, reasons = [], [], []
    for k in order:
        fs = by_value[k]
        b = winner if winner and k == value_key(winner) else best_of(fs)
        values.append(b.display)
        sources.append(Source(url=b.url, snapshot_id=b.snapshot_id, quote=b.quote))
        if winner and k == value_key(winner):
            continue
        reasons.append(_loser_reason(b.display, fs, latest, winner))

    head = topic(rep.product, rep.metric, (winner or rep).qual)
    if winner and rep.product in STATEMENT_PRODUCTS:
        why = (f"{winner.display} is current: it is the most recently published statement "
               f"({describe_source(winner)}, published {winner.effective or 'undated'}).")
        resolution = winner.display
    elif winner:
        why = (f"{winner.display} is current: it is on the {describe_source(winner)}"
               + (f", effective {winner.effective}" if winner.effective else "")
               + ", the most authoritative valid source on the latest snapshot.")
        resolution = winner.display
    else:
        expired = [f for f in in_latest if not f.valid_on(latest.ref)]
        if expired:
            why = "No current value: every value still on the site is expired or not yet effective."
        else:
            last = max(f.taken_on for f in cluster)
            why = f"No current value: this item no longer appears on the website after {last}."
        resolution = None
    reason = why + (" " + " ".join(reasons) if reasons else "")
    merge_key = (rep.product, rep.metric, replace(rep.qual, segment="personal", wrapper=None),
                 tuple(sorted(by_value, key=repr)), resolution)
    return Conflict(topic=head, values=values, sources=sources, resolution=resolution, reason=reason), merge_key


def _loser_reason(display: str, fs: list[Fact], latest, winner: Fact | None) -> str:
    cur = [f for f in fs if f.snapshot_id == latest.snapshot_id]
    if winner is not None and winner.product in STATEMENT_PRODUCTS:
        pool = cur or fs
        dated = [f for f in pool if f.effective]
        if not dated:
            return f"{display} appears only in undated text ({describe_source(pool[0])})."
        f = max(dated, key=lambda x: x.effective)
        return f"{display} was last stated in an older release ({describe_source(f)}, published {f.effective})."
    if cur:
        expired = [f for f in cur if not f.valid_on(latest.ref)]
        if expired and len(expired) == len(cur):
            f = expired[0]
            when = f"expired {f.expires}" if f.expires and f.expires < latest.ref else f"not effective until {f.effective}"
            return f"{display} ({describe_source(f)}) is {when}."
        f = max(cur, key=lambda x: x.authority)
        if winner and f.authority < winner.authority:
            return f"{display} is a stale copy on a lower-authority {KIND_NAMES.get(f.page_kind, f.page_kind)} ({describe_source(f)})."
        if winner and (f.effective or "") < (winner.effective or ""):
            return f"{display} ({describe_source(f)}) carries an older effective date ({f.effective or 'none'})."
        return f"{display} ({describe_source(f)}) is outranked by the winning page."
    last = max(f.taken_on for f in fs)
    f = max((x for x in fs if x.taken_on == last), key=lambda x: x.authority)
    return f"{display} was shown through {last} ({describe_source(f)}) and has since been replaced."


def _merge_mirrors(results: list[tuple[Conflict, tuple]]) -> list[tuple[Conflict, tuple]]:
    """Business and IRA tables that mirror the personal table with the same history are
    one contradiction, not three."""
    kept: dict[tuple, tuple[Conflict, tuple]] = {}
    extra: dict[tuple, int] = defaultdict(int)
    for c, key in results:
        if key in kept:
            extra[key] += 1
            prev = kept[key][0]
            if "business" in prev.topic or "IRA" in prev.topic:
                if not ("business" in c.topic or "IRA" in c.topic):
                    kept[key] = (c, key)
            continue
        kept[key] = (c, key)
    out = []
    for key, (c, k) in kept.items():
        if extra[key]:
            c = Conflict(topic=c.topic, values=c.values, sources=c.sources, resolution=c.resolution,
                         reason=c.reason + f" The same values appear on {extra[key]} mirrored business/IRA table(s).")
        out.append((c, k))
    return out
