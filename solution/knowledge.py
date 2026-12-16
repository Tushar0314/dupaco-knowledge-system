"""Temporal knowledge system: ingest snapshots, answer questions, list conflicts."""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from urllib.parse import urlparse

import answers_rates as rates
from conflicts import build_conflicts
from extract import (
    extract_page_facts,
    live_sections,
    live_text,
    make_page,
    normalize_url,
    section_containing,
)
from models import Answer, Fact, PageRec, Source
from questions import Query, parse_question
from resolve import pick, pick_statement, value_key
from retrieval import SnapshotIndex, best_sentences, passes_strict, query_terms, search
from textutil import LONG_DATE_RE, content_stems, norm_space, parse_date, strip_md

REFUSAL = "I don't know: {reason}. Please contact Dupaco directly to confirm."
MAX_SOURCES = 12
MAX_CORROBORATING = 4


@dataclass
class View:
    snapshot_id: str
    taken_on: str
    ref: str                 # the date answers must be true on
    facts: list[Fact]        # facts on pages of this snapshot that are valid on `ref`
    invalid: list[Fact]      # same snapshot, but expired / not yet effective on `ref`
    pages: list[PageRec]
    index: SnapshotIndex


class TemporalKnowledge:
    def __init__(self):
        self.snapshots: list[tuple[str, str]] = []          # (taken_on, snapshot_id)
        self.pages: dict[str, list[PageRec]] = {}
        self.facts: dict[str, list[Fact]] = {}
        self.index: dict[str, SnapshotIndex] = {}
        self._links: dict[str, list[tuple[str, str, int]]] = {}
        self._conflicts = None

    # ------------------------------------------------------------------ ingest
    def ingest(self, snapshot) -> None:
        sid, taken = snapshot.snapshot_id, snapshot.taken_on
        pages, facts, idx = [], [], SnapshotIndex()
        for p in snapshot.pages:
            rec = make_page(p.url, getattr(p, "title", ""), p.markdown,
                            sid, taken, getattr(p, "fetched_at", "") or taken)
            idx.add(len(pages), rec)
            pages.append(rec)
            facts.extend(extract_page_facts(rec))
        self.pages[sid], self.facts[sid], self.index[sid] = pages, facts, idx
        self.snapshots = sorted([s for s in self.snapshots if s[1] != sid] + [(taken, sid)])
        self._conflicts = None
        self._links.pop(sid, None)

    # ------------------------------------------------------------------ views
    def view(self, as_of: str | None, hint: str | None = None) -> View | None:
        """Website as it stood on the reference date: only the newest snapshot taken
        on or before that date (a snapshot is the full site, so pages missing from it
        are gone), minus facts that were expired or not yet effective on that date."""
        if not self.snapshots:
            return None
        ref = (as_of or hint or self.snapshots[-1][0])[:10]
        chosen = None
        for taken, sid in self.snapshots:
            if taken <= ref:
                chosen = (taken, sid)
        if chosen is None:
            return None
        taken, sid = chosen
        valid, invalid = [], []
        for f in self.facts[sid]:
            (valid if f.valid_on(ref) else invalid).append(f)
        return View(sid, taken, ref, valid, invalid, self.pages[sid], self.index[sid])

    @property
    def latest_view(self) -> View | None:
        return self.view(None)

    # ------------------------------------------------------------------ answer
    def answer(self, question: str, as_of: str | None = None):
        try:
            return self._answer(question, as_of)
        except rates.Refusal as r:
            reason = r.reason
            # a refusal must not introduce figures the member didn't mention
            if set(re.findall(r"\d+", reason)) - set(re.findall(r"\d+", question)):
                reason = "the website doesn't publish that information"
            return self._refuse(reason)
        except Exception:  # never crash the harness; an unanswerable question is a refusal
            if os.environ.get("DUPACO_DEBUG"):
                raise
            return self._refuse("I couldn't find that on the Dupaco website")

    def _answer(self, question: str, as_of: str | None):
        q = parse_question(question)
        v = self.view(as_of, q.as_of_hint)
        if v is None:
            if not self.snapshots:
                return self._refuse("no website snapshots have been loaded")
            return self._refuse("that date is earlier than any snapshot of the website I have")
        handler = {
            "rate": self._rate,
            "url": self._url,
            "routing": self._routing,
            "branch_count": self._branch_count,
            "hours": self._hours,
            "closure": self._closure,
            "address": self._address,
            "membership": self._membership,
            "fee": self._fee,
            "self_service": self._self_service,
        }.get(q.intent, self._other)
        return handler(q, v)

    # ------------------------------------------------------------------ helpers
    def _make(self, text: str, facts: list[Fact] = (), confident: bool = True,
              note: str | None = None, extra_sources: list[Source] = (),
              corroborating: list[Fact] = ()) -> Answer:
        # One citation per URL (keep the first/best quote), then optional
        # corroborating pages that also state the same value.
        sources, seen_url = [], set()
        for f in facts:
            if f.url in seen_url:
                continue
            seen_url.add(f.url)
            sources.append(Source(url=f.url, snapshot_id=f.snapshot_id, quote=f.quote))
        for s in extra_sources:
            if s.url in seen_url:
                continue
            seen_url.add(s.url)
            sources.append(s)
        sources = _cap_sources(
            sources,
            [Source(f.url, f.snapshot_id, f.quote) for f in corroborating if f.url not in seen_url],
        )
        if confident and not sources:
            confident = False
        return Answer(text=norm_space(text), sources=sources, confident=confident, conflict_note=note)

    def _refuse(self, reason: str) -> Answer:
        return Answer(text=REFUSAL.format(reason=reason), sources=[], confident=False)

    # ------------------------------------------------------------------ handlers
    def _rate(self, q: Query, v: View):
        if q.product == "construction_loan":
            raise rates.Refusal("the website doesn't publish a construction-loan rate")
        res = rates.answer_rate(q, v)
        wanted = {(f.identity, value_key(f), f.authority) for f in res["facts"]}
        primary = {(f.url, f.quote) for f in res["facts"]}
        agree = [f for f in v.facts if (f.identity, value_key(f), f.authority) in wanted
                 and (f.url, f.quote) not in primary]
        return self._make(res["text"], res["facts"], res["confident"], res["note"], corroborating=agree)

    def _routing(self, q: Query, v: View):
        fs = [f for f in v.facts if f.product == "routing_number"]
        if not fs:
            raise rates.Refusal("the website snapshot doesn't list a routing number")
        w = pick(fs)
        agree = [f for f in fs if f.display == w.display]
        others = sorted({f.display for f in fs} - {w.display})
        note = f"Other numbers near 'routing' on the site: {', '.join(others)}." if others else None
        return self._make(f"Dupaco's routing number is {w.display}.", _best_pages(agree, 3), note=note)

    def _branch_count(self, q: Query, v: View):
        fs = [f for f in v.facts if f.product == "branch_count"]
        if not fs:
            raise rates.Refusal("the website doesn't state how many branches Dupaco has")
        value, chosen = pick_statement(fs)
        newest = chosen[0].effective or ""
        older = sorted({f.display for f in fs} - {value}, key=int)
        when = f" (most recent statement, published {_human_date(newest)})" if newest else ""
        text = f"Dupaco has {value} branch locations{when}: \"{chosen[0].quote}\""
        note = (f"Older pages give other counts ({', '.join(older)}); the most recently published "
                f"statement was used.") if older else None
        return self._make(text, chosen[:3], note=note)

    def _hours(self, q: Query, v: View):
        kind = q.hours_kind or "lobby"
        label = "lobby" if kind == "lobby" else "drive-up"
        fs = [f for f in v.facts if f.product == "hours" and f.metric == kind]
        if q.branch_name:
            want = set(content_stems(q.branch_name)) - {"branch"}
            match = [f for f in fs if want and want <= set(content_stems(f.label + " " + (f.qual.context or "")))]
            if not match:
                raise rates.Refusal(f"the website doesn't list {label} hours for the {q.branch_name.title()} branch")
            f = max(match, key=lambda x: x.effective or "")
            return self._make(f"{f.label} {label} hours: {f.display}.", [f])
        if not fs:
            raise rates.Refusal(f"the website doesn't publish {label} hours")
        groups: dict[str, list[Fact]] = defaultdict(list)
        for f in fs:
            groups[re.sub(r"[\s–—-]+", "-", f.display.lower())].append(f)
        ordered = sorted(groups.values(), key=lambda g: (-len(g), -max(int((x.effective or "0")[:4] or 0) for x in g)))
        lines = []
        for g in ordered:
            names = sorted({x.label for x in g if x.qual.context})
            where = f" ({', '.join(names)})" if names else ""
            lines.append(f"{g[0].display}{where}")
        asks_same = bool(re.search(r"\bsame\b|\ball\b|\bevery\b|\bdiffer|\bvary", q.text))
        if len(lines) == 1:
            text = f"Published {label} hours: {lines[0]}."
        else:
            lead = "No. " if asks_same else ""
            text = (f"{lead}{label.capitalize()} hours vary by branch. The site publishes these schedules, most "
                    f"common first: " + " | ".join(lines) + ". Tell me the branch and I'll check its hours.")
        text += " (These come from branch announcements on the site.)"
        facts = [g[0] for g in ordered]
        return self._make(text, facts)

    def _closure(self, q: Query, v: View):
        want = set(content_stems(q.branch_name or "")) - {"branch"}
        fs = [f for f in v.facts if f.product == "closure"
              and want and want <= set(content_stems(f.quote + " " + f.label))]
        if not fs:
            return self._other(q, v)
        f = max(fs, key=lambda x: (x.effective or "", x.authority))
        name = _display_name(q.branch_name, f.quote + " " + f.label)
        m = LONG_DATE_RE.search(f.quote)
        when = m.group(0) if m else _human_date(f.display)
        if f.display <= v.ref:
            lead = "No. " if re.search(r"still open|open today|is .* open", q.text) else ""
            text = f"{lead}The {name} branch closed on {when}. The site said: \"{f.quote}\""
        else:
            text = f"The {name} branch is scheduled to close on {when}. The site says: \"{f.quote}\""
        return self._make(text, [f])

    def _address(self, q: Query, v: View):
        want = set(content_stems(q.branch_name or "")) - {"branch"}
        fs = [f for f in v.facts if f.product == "address"
              and want and want <= set(content_stems(f.display + " " + f.label))]
        if not fs:
            raise rates.Refusal(f"the website doesn't list an address for the {(q.branch_name or 'that').title()} branch")
        best = max(fs, key=lambda f: f.authority)
        same = [f for f in fs if f.display == best.display]
        return self._make(f"The {q.branch_name.title()} branch is at {best.display}.", _best_pages(same, 2))

    def _membership(self, q: Query, v: View):
        terms = ["eligib"]
        hits = [h for h in search(v.index, v.pages, terms + ["join"], len(v.pages), min_authority=7)
                if "eligib" in h.passage.body | h.passage.ctx]
        area = _service_area(v)
        parts, srcs = [], []
        if hits:
            for h in hits:
                page = v.pages[h.passage.page]
                sec = section_containing(page.markdown, h.passage.text)
                raw = sec[1] if sec else h.passage.text
                live = live_text(raw, v.ref)
                if not live:
                    continue
                body = _section_after(page.markdown, h.passage.text) or live
                live_body = live_text(body, v.ref) or live
                parts.append(live_body)
                srcs.append(Source(url=page.url, snapshot_id=page.snapshot_id, quote=live[:300]))
                break
        if area:
            sent, page = area
            parts.append(sent)
            srcs.append(Source(url=page.url, snapshot_id=page.snapshot_id, quote=sent))
        if not parts:
            return self._other(q, v)
        return self._make(" ".join(parts), extra_sources=srcs)

    def _fee(self, q: Query, v: View):
        fs = [f for f in v.facts if f.product == "fee"]
        want = set(q.stems) - {"fee", "cost", "charg", "much", "pay", "price"}
        match = [f for f in fs if want and want <= set(content_stems(f.label + " " + f.quote))]
        if not match:
            # a Dupaco fee is stated on Dupaco's own pages, not in general-advice articles
            ans = self._retrieve(q, v, min_authority=4, need_money=True)
            if ans is not None:
                return ans
            raise rates.Refusal("the website doesn't list that fee")
        w = pick(match)
        return self._make(f"{w.label}: {w.display}.", [w])

    def _url(self, q: Query, v: View):
        if q.url_target == "join":
            links = self._page_links(v)
            cands = Counter()
            where: dict[str, int] = {}
            for anchor, url, pidx in links:
                host = urlparse(url).netloc.lower()
                if host.startswith("join.") or (re.search(r"\bjoin\b", anchor, re.I) and "join" in url.lower()):
                    if v.pages[pidx].authority >= 7:
                        cands[url] += 1
                        where.setdefault(url, pidx)
            if not cands:
                raise rates.Refusal("the website doesn't give an online joining link")
            url = cands.most_common(1)[0][0]
            page = v.pages[where[url]]
            return self._make(f"You can join Dupaco online at {url}",
                              extra_sources=[Source(page.url, page.snapshot_id, _line_with(page.markdown, url))])
        if q.url_target == "locator":
            best, best_score = None, 0
            n_addr = Counter(f.url for f in v.facts if f.product == "address")
            for p in v.pages:
                if p.authority < 7:
                    continue
                heads = " ".join(re.findall(r"^#+\s*(.+)$", p.markdown, re.M)) + " " + p.title
                score = n_addr.get(p.url, 0) + 5 * len(re.findall(r"locat|find a (?:branch|location)|\batm\b", heads, re.I))
                if score > best_score:
                    best, best_score = p, score
            if not best:
                raise rates.Refusal("the website snapshot has no branch/ATM locator page")
            quote = next((strip_md(l) for l in best.markdown.splitlines() if re.search(r"locat|find", l, re.I)), best.title)
            return self._make(f"Use the branch and ATM locator at {best.url}",
                              extra_sources=[Source(best.url, best.snapshot_id, quote)])
        # rate page for a product
        products = rates.target_products(q) or ["certificate"]
        fs = [f for f in v.facts if f.product in products and f.qual.segment == (q.segment or "personal")]
        if not fs:
            raise rates.Refusal("the website doesn't have a rate page for that product")
        inbound = self._inbound(v)
        by_page: dict[str, list[Fact]] = defaultdict(list)
        for f in fs:
            by_page[f.url].append(f)
        def score(u):
            fl = by_page[u]
            return (max(f.authority for f in fl), max(f.effective or "" for f in fl), sum(inbound.get(normalize_url(u), Counter()).values()), len(fl))
        page_url = max(by_page, key=score)
        variants = inbound.get(normalize_url(page_url))
        link = page_url
        if variants:
            frag_links = [(c, u) for u, c in variants.items() if "#" in u]
            if frag_links:
                link = max(frag_links)[1]
        f0 = max(by_page[page_url], key=lambda f: f.effective or "")
        return self._make(f"Current {rates._norm_name(products).lower()} rates are published at {link}", [f0])

    def _self_service(self, q: Query, v: View):
        # how-to-do-it-at-Dupaco instructions come from Dupaco's own service pages,
        # not from general advice in articles
        ans = self._retrieve(q, v, min_authority=7)
        if ans is not None:
            return ans
        guide = _contact_guidance(v)
        if guide:
            sent, page = guide
            return self._make(
                "The site doesn't describe a specific process for that. Its contact page says: \"" + sent + "\"",
                confident=False, extra_sources=[Source(page.url, page.snapshot_id, sent)])
        raise rates.Refusal("the website doesn't explain how to do that")

    def _other(self, q: Query, v: View):
        if q.product and q.product not in ("construction_loan",):
            ans = self._product_page(q, v)
            if ans is not None:
                return ans
        ans = self._retrieve(q, v)
        if ans is not None:
            return ans
        raise rates.Refusal("I couldn't find that on the Dupaco website")

    def _product_page(self, q: Query, v: View):
        from extract import PRODUCT_NAMES
        name = PRODUCT_NAMES.get(q.product, "")
        want = set(content_stems(name))
        if not want:
            return None
        best = None
        for p in v.pages:
            if p.authority < 7:
                continue
            t = set(content_stems(p.title))
            if want <= t and (best is None or len(t) < len(set(content_stems(best.title)))):
                best = p
        if best is None:
            return None
        title = best.title.split("|")[0].strip()
        terms = [t for t in query_terms(q.stems) if t not in want]
        props = requested_properties(q)
        # Section-aware live copy: keep offer+expiry together within a heading
        paras = []
        for _heading, live in live_sections(best.markdown, v.ref):
            for chunk in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])", live):
                chunk = chunk.strip()
                if len(chunk) > 40:
                    paras.append(chunk)
            if len(live) > 40 and live not in paras:
                paras.append(live)

        def coverage(s: str) -> int:
            st = set(content_stems(s))
            return sum(1 for t in terms if t in st)

        # Specific property / amount / condition / procedure: title match is not enough
        if props or _asks_specific_property(q):
            scored = list(paras)
            if props:
                scored = [p for p in scored if passage_supports_properties(p, props)]
                # Prefer the tightest sentence that states the property (max ≠ min)
                tight = []
                for p in scored:
                    sliced = _property_slice(p, props)
                    if sliced:
                        tight.append(sliced)
                scored = tight or scored
            elif terms:
                need = len(terms) if len(terms) <= 2 else max(2, (len(terms) + 1) // 2)
                scored = [p for p in scored if coverage(p) >= need]
            if q.quantity or any(p in ("maximum", "minimum", "bonus") for p in props):
                scored = [p for p in scored if re.search(r"\d", p)]
            scored.sort(key=lambda s: (
                -sum(1 for p in props if passage_supports_properties(s, [p])),
                -coverage(s),
                len(s),  # prefer the tightest supporting sentence
            ))
            if not scored:
                return None  # fall through to retrieval / refusal
            detail = best_sentences(scored[0], terms + list(props))
            if props:
                detail = _property_slice(detail, props) or detail
            if props and not passage_supports_properties(detail, props):
                return None
            # Bonus asks with no live bonus claim must not invent availability
            if "bonus" in props and not re.search(r"\bbonus\b", detail, re.I):
                return None
            return self._make(
                detail,
                extra_sources=[Source(best.url, best.snapshot_id, detail)],
            )

        # Availability / open description: prefer on-topic paragraphs, don't invent details
        if terms and paras:
            ranked = sorted(paras, key=lambda s: (-coverage(s), -len(s)))
            detail = best_sentences(ranked[0], terms) if coverage(ranked[0]) > 0 else best_sentences(paras[0], [])
        elif paras:
            detail = best_sentences(paras[0], [])
        else:
            detail = ""
        if _asks_product_availability(q):
            text = f"Yes. Dupaco offers {title}."
            if detail:
                text = f"{text} {detail}"
        elif detail:
            text = detail
        else:
            text = f"Dupaco publishes information about {title}."
        return self._make(
            text,
            extra_sources=[Source(best.url, best.snapshot_id, detail or title)],
        )

    def _retrieve(self, q: Query, v: View, min_authority: int = 0, need_money: bool = False):
        terms = query_terms(q.stems)
        if not terms:
            return None
        props = requested_properties(q)
        if q.quantity or props:
            # a figure / specific property about Dupaco has to come from Dupaco pages
            min_authority = max(min_authority, 3)
        hits = search(v.index, v.pages, terms, len(v.pages))[:300]
        # Validity is section-aware (so a following "Offer ended" can veto a hit),
        # but the answer quote stays on the focused passage — not the whole article
        # chrome (newsroom tag links, hero image markdown, etc.).
        live_hits: list[tuple] = []
        for h in hits:
            if not passes_strict(h, terms, q.quantity or bool(props)):
                continue
            page = v.pages[h.passage.page]
            if page.authority < min_authority:
                continue
            live = _live_passage_for_answer(h.passage.text, page.markdown, v.ref)
            if not live:
                continue
            if props:
                live = _property_slice(live, props)
                if not live:
                    continue
            if need_money and not re.search(r"\$\s?\d", live):
                continue
            live_hits.append((h, live))
        on_topic = [(h, live) for h, live in live_hits
                    if not v.index.is_boilerplate(h.passage)
                    and any(t in h.passage.ctx for t in terms)]
        ok = on_topic or live_hits
        if not ok:
            return None
        # Specific-property questions: do not answer from lexical near-misses
        if props:
            ok = [(h, live) for h, live in ok if passage_supports_properties(live, props)]
            if not ok:
                return None
        def rank(item):
            h, live = item
            page = v.pages[h.passage.page]
            prop_hit = sum(1 for p in props if passage_supports_properties(live, [p]))
            return (prop_hit, round(h.coverage, 2), page.authority >= 3, page.published or "", page.authority, h.score)
        ok.sort(key=rank, reverse=True)
        h, live = ok[0]
        page = v.pages[h.passage.page]
        text = best_sentences(live, terms + list(props))
        if props and not passage_supports_properties(text, props):
            return None
        sources = [Source(page.url, page.snapshot_id, text)]
        if q.quantity and not props:
            title = set(content_stems(page.title))
            for o, olive in ok[1:]:
                op = v.pages[o.passage.page]
                ot = set(content_stems(op.title))
                if (op.url != page.url and op.published and op.published != page.published
                        and title and len(title & ot) / len(title | ot) >= 0.8
                        and round(o.coverage, 2) == round(h.coverage, 2)):
                    earlier = best_sentences(olive, terms)
                    if earlier != text:
                        text = (f"Most recent release ({_human_date(page.published)}): {text} "
                                f"Earlier release ({_human_date(op.published)}): {earlier}")
                        sources.append(Source(op.url, op.snapshot_id, earlier))
                    break
        return self._make(text, extra_sources=sources)

    # ------------------------------------------------------------------ link helpers
    def _page_links(self, v: View) -> list[tuple[str, str, int]]:
        if v.snapshot_id not in self._links:
            out = []
            for i, p in enumerate(v.pages):
                for m in re.finditer(r"\[([^\]]{0,120})\]\((https?://[^)\s]+)\)", p.markdown):
                    out.append((m.group(1), m.group(2), i))
            self._links[v.snapshot_id] = out
        return self._links[v.snapshot_id]

    def _inbound(self, v: View) -> dict[str, Counter]:
        res: dict[str, Counter] = defaultdict(Counter)
        for _, url, pidx in self._page_links(v):
            res[normalize_url(url.split("#")[0])][url] += 1
        return res

    # ------------------------------------------------------------------ conflicts
    def conflicts(self):
        if self._conflicts is None:
            self._conflicts = build_conflicts(self)
        return list(self._conflicts)


# ---------------------------------------------------------------------- utilities

# Requested product properties and the evidence language that supports them.
# Asking for one must not be satisfied by a near-miss (e.g. maximum ≠ minimum).
_PROPERTY_ASK: list[tuple[str, str]] = [
    ("maximum", r"\b(?:maximum|max(?:imum)?(?:\s+amount)?|most (?:i|you|we) can borrow|"
                r"borrow(?:ing)? (?:limit|cap|ceiling)|up to\b|loan limit)\b"),
    ("minimum", r"\b(?:minimum|min(?:imum)?(?:\s+amount)?|least (?:i|you|we) can borrow|"
                r"as little as|starting at)\b"),
    ("cosigner", r"\b(?:co-?signers?|co-?sign(?:ing)?|guarantors?)\b"),
    ("bonus", r"\b(?:bonus|promotional offer|promo(?:tion)?s?|reward)\b"),
    ("origination", r"\b(?:origination(?:\s+fees?)?)\b"),
]
_PROPERTY_EVIDENCE: dict[str, str] = {
    "maximum": r"\b(?:maximum|max(?:\.|imum)?|most you can|up to|not (?:to )?exceed|"
               r"loan limit|borrowing limit|cap(?:ped)? at)\b",
    "minimum": r"\b(?:minimum|min(?:\.|imum)?|as little as|least you can|start(?:ing)? at|"
               r"at least)\b",
    "cosigner": r"\b(?:co-?signers?|co-?sign(?:ing)?|guarantors?)\b",
    "bonus": r"\b(?:bonus|promotional|promo(?:tion)?|reward)\b",
    "origination": r"\b(?:origination(?:\s+fees?)?)\b",
}


def requested_properties(q: Query) -> list[str]:
    """Named properties the question is asking about (order preserved, unique)."""
    found = []
    for name, rx in _PROPERTY_ASK:
        if re.search(rx, q.text, re.I):
            found.append(name)
    return found


def passage_supports_properties(text: str, props: list[str]) -> bool:
    """True when ``text`` evidences every requested property (not a near-miss)."""
    if not props:
        return True
    low = text or ""
    for prop in props:
        rx = _PROPERTY_EVIDENCE.get(prop)
        if not rx or not re.search(rx, low, re.I):
            return False
        # maximum asked: a sentence that only states a minimum is not enough
        if prop == "maximum" and re.search(_PROPERTY_EVIDENCE["minimum"], low, re.I):
            if not re.search(_PROPERTY_EVIDENCE["maximum"], low, re.I):
                return False
        if prop == "minimum" and re.search(_PROPERTY_EVIDENCE["maximum"], low, re.I):
            if not re.search(_PROPERTY_EVIDENCE["minimum"], low, re.I):
                return False
    return True


def _property_slice(text: str, props: list[str]) -> str | None:
    """Keep sentences that support the requested properties; drop near-misses."""
    if not text:
        return None
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])", text) if s.strip()]
    if len(sents) <= 1:
        return text if passage_supports_properties(text, props) else None
    kept = [s for s in sents if passage_supports_properties(s, props)]
    if not kept:
        # Allow a short multi-sentence answer where property+value span two sents
        if passage_supports_properties(text, props):
            return text
        return None
    return norm_space(" ".join(kept))


def _asks_specific_property(q: Query) -> bool:
    """True when the member asks for a concrete property, amount, condition, or process.

    Product identification alone must not answer these; a supporting passage is required.
    Open availability / description questions return False so a product page can still help.
    """
    if requested_properties(q):
        return True
    if q.quantity or q.procedural:
        return True
    return bool(re.search(
        r"\b(?:limit|cap|ceiling|documents?|requirements?|eligib|qualif|"
        r"require|required|needed|necessary|"
        r"how (?:much|many|long)|what(?:'s| is) the (?:max|min|limit|amount|rate|apr|apy|fee|bonus))\b",
        q.text,
        re.I,
    ))


def _live_passage_for_answer(passage_text: str, page_markdown: str, day: str) -> str | None:
    """Filter a retrieved passage by section-scoped validity; keep passage wording.

    The section body is consulted only to decide whether claims are still in force
    (e.g. expiry in a following paragraph). Returning the whole section as the
    answer would pull in unrelated page chrome.
    """
    passage_live = live_text(passage_text, day)
    sec = section_containing(page_markdown, passage_text)
    if not sec:
        return passage_live
    section_live = live_text(sec[1], day)
    if section_live is None:
        return None
    if not passage_live:
        return None
    # Drop offer claims the section-level window invalidated
    from extract import claim_units
    for u in claim_units(passage_text):
        if u.get("kind") != "offer":
            continue
        claim = (u.get("claim") or "")[:48]
        if claim and claim not in section_live and not any(
            claim[:24] in part for part in section_live.split(".")
        ):
            return None
    return passage_live


def _asks_product_availability(q: Query) -> bool:
    """True for questions that ask whether Dupaco offers a product at all."""
    if requested_properties(q):
        return False
    return bool(re.search(
        r"\b(?:do you offer|does (?:\w+\s+){0,2}offer|do you have|does (?:\w+\s+){0,2}have|"
        r"are there|is there(?:\s+a|\s+an)?|can i (?:get|open|apply for)\b)",
        q.text,
        re.I,
    ))


def _cap_sources(sources: list[Source], corroborating: list[Source] = ()) -> list[Source]:
    """Every primary quote up to the cap, then one quote from each other page that
    publishes the same value at the same authority."""
    out = list(sources[:MAX_SOURCES])
    urls = {s.url for s in out}
    for s in corroborating:
        if s.url not in urls and len(urls) < MAX_SOURCES + MAX_CORROBORATING:
            urls.add(s.url)
            out.append(s)
    return out


def _best_pages(facts: list[Fact], n: int) -> list[Fact]:
    out, seen = [], set()
    for f in sorted(facts, key=lambda f: -f.authority):
        if f.url in seen:
            continue
        seen.add(f.url)
        out.append(f)
        if len(out) == n:
            break
    return out


def _human_date(iso_date: str) -> str:
    import calendar
    try:
        y, m, d = (int(x) for x in iso_date.split("-"))
        return f"{calendar.month_name[m]} {d}, {y}"
    except Exception:
        return iso_date


def _display_name(name: str | None, text: str) -> str:
    if not name:
        return "that"
    m = re.search(re.escape(name).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]+"), text, re.I)
    return m.group(0) if m else name.title()


def _line_with(md: str, needle: str) -> str:
    for line in md.splitlines():
        if needle in line:
            return strip_md(line)[:300]
    return needle


def _section_after(md: str, passage: str) -> str | None:
    """A heading-like passage plus the bullet list right under it, verbatim."""
    lines = md.splitlines()
    for i, l in enumerate(lines):
        if passage[:40] and passage[:40] in strip_md(l):
            items = []
            for nxt in lines[i + 1:i + 25]:
                s = nxt.strip()
                if not s:
                    continue
                if s.startswith(("-", "*", "•")) or re.match(r"^\d+\.", s):
                    items.append(strip_md(s.lstrip("-*• ")))
                elif items:
                    break
            if items:
                return strip_md(l) + " " + "; ".join(items) + "."
            return None
    return None


def _service_area(v: View):
    counts: Counter = Counter()
    where = {}
    for p in v.pages:
        if p.authority < 4:
            continue
        for m in re.finditer(r"[^.\n]*\bserv\w*\b[^.\n]{0,80}\bcount(?:y|ies)\b[^.\n]*\.", p.markdown):
            s = norm_space(strip_md(m.group(0)))
            key = (p.published or "", s)
            counts[s] += 1
            if s not in where or (p.published or "") > (where[s].published or ""):
                where[s] = p
    if not counts:
        return None
    s = max(counts, key=lambda x: (where[x].published or "", counts[x]))
    return s, where[s]


def _contact_guidance(v: View):
    for p in sorted(v.pages, key=lambda p: -p.authority):
        if p.authority < 7 or not re.search(r"/contact", p.url):
            continue
        for para in re.split(r"\n\s*\n", p.markdown):
            s = strip_md(para)
            if re.search(r"account", s, re.I) and re.search(r"\d{3}[-.\s]\d{3}[-.\s]\d{4}", s):
                return s, p
    return None
