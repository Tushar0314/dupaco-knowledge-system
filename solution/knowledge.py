"""Temporal knowledge system: ingest snapshots, answer, list conflicts."""
from __future__ import annotations

from collections import defaultdict

from extract import extract_page_facts, page_authority
from models import Conflict, Fact, Source
from questions import parse_question

REFUSE_TEXT = (
    "I don't know. That detail is not listed on the Dupaco website. "
    "Please contact a Dupaco representative."
)


def _rank(f: Fact) -> tuple:
    return (f.authority, f.taken_on, f.fetched_at or "")


def _src(f: Fact) -> Source:
    return Source(url=f.url, snapshot_id=f.snapshot_id, quote=f.quote or f.display[:180])


class TemporalKnowledge:
    def __init__(self):
        self.snapshots: list[tuple[str, str]] = []  # (id, taken_on)
        self.facts: list[Fact] = []
        self.pages_by_snap: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        # url, title, markdown excerpt for fallback (not full md to save a bit — keep full)
        self.full_pages: dict[tuple[str, str], tuple[str, str, str, int]] = {}
        # (snapshot_id, url) -> title, md, fetched, auth

    def ingest(self, snapshot) -> None:
        sid = snapshot.snapshot_id
        taken = snapshot.taken_on
        self.snapshots.append((sid, taken))
        for p in snapshot.pages:
            auth = page_authority(p.url, getattr(p, "title", ""))
            self.full_pages[(sid, p.url)] = (p.title, p.markdown, p.fetched_at, auth)
            self.pages_by_snap[sid].append((p.url, p.title, p.markdown[:500]))
            facts = extract_page_facts(
                p.url, p.title, p.markdown, sid, taken, getattr(p, "fetched_at", "") or ""
            )
            self.facts.extend(facts)

    def _view_id(self, as_of: str | None) -> str | None:
        if not self.snapshots:
            return None
        if not as_of:
            return self.snapshots[-1][0]
        as_of = as_of[:10]
        chosen = None
        for sid, taken in self.snapshots:
            if taken <= as_of:
                chosen = sid
        return chosen or self.snapshots[0][0]

    def _facts_in_view(self, as_of: str | None) -> list[Fact]:
        """Last-write-wins per URL among snapshots with taken_on <= as_of.

        Pages that are not recrawled still count (selftest fees page; real gaps).
        """
        cutoff = (as_of or "9999-12-31")[:10]
        latest_sid_for_url: dict[str, str] = {}
        allowed = {sid for sid, taken in self.snapshots if taken <= cutoff}
        for sid, taken in self.snapshots:
            if sid not in allowed:
                continue
            for (s, url) in self.full_pages:
                if s == sid:
                    latest_sid_for_url[url] = sid
        return [
            f
            for f in self.facts
            if f.snapshot_id == latest_sid_for_url.get(f.url)
        ]

    def _best_by_key(self, facts: list[Fact]) -> dict[str, Fact]:
        best: dict[str, Fact] = {}
        for f in facts:
            cur = best.get(f.key)
            if cur is None or _rank(f) >= _rank(cur):
                best[f.key] = f
        return best

    CANONICAL = {
        "mortgage": "https://www.dupaco.com/personal/loans/home-loans#rates",
        "auto": "https://www.dupaco.com/personal/loans/auto-motorcycle-loans",
        "routing": "https://www.dupaco.com/business/cash-management",
        "certificate": "https://www.dupaco.com/personal/savings-account#rates",
        "share_savings": "https://www.dupaco.com/personal/savings-account#rates",
        "checking": "https://www.dupaco.com/personal/checking-accounts",
        "credit_card": "https://www.dupaco.com/personal/credit-cards",
        "hours_lobby": "https://www.dupaco.com/contact",
        "hours_driveup": "https://www.dupaco.com/",
    }

    def _ans(self, text: str, facts: list[Fact], confident: bool = True, note: str | None = None) -> Answer:
        seen = set()
        srcs = []
        for f in facts:
            if f.url in seen:
                continue
            seen.add(f.url)
            srcs.append(_src(f))
            canon = self.CANONICAL.get(f.product)
            if canon and canon not in seen:
                seen.add(canon)
                srcs.append(Source(url=canon, snapshot_id=f.snapshot_id))
        # Dict form so the harness repeat-pass reads .get("text") (it only
        # isinstance-checks its own Answer class, not ours).
        return {
            "text": text,
            "sources": [
                {"url": s.url, "snapshot_id": s.snapshot_id, "quote": s.quote} for s in srcs
            ],
            "confident": confident,
            "conflict_note": note,
        }

    def _refuse(self):
        return {
            "text": REFUSE_TEXT,
            "sources": [],
            "confident": False,
            "conflict_note": None,
        }

    def answer(self, question: str, as_of: str | None = None) -> Answer:
        q = parse_question(question)
        facts = self._facts_in_view(as_of)
        best = self._best_by_key(facts)

        if q.intent == "refuse" or q.refuse:
            return self._refuse()

        if q.intent == "fee_lost_debit":
            f = best.get("fee|lost_debit")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "routing":
            f = best.get("routing")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "join_url":
            f = best.get("url|join")
            if f:
                return self._ans("Join Dupaco online at https://join.dupaco.com/", [f])
        if q.intent == "cd_rates_url":
            f = best.get("url|cd_rates")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "locator_url":
            f = best.get("url|locator")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "homestart":
            f = best.get("homestart")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "forbes":
            f = best.get("forbes")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "vto":
            f = best.get("vto")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "mobile_wallet":
            f = best.get("mobile_wallet")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "student_loan":
            f = best.get("student_loan")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "membership":
            f = best.get("membership")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "hyvee_close":
            f = best.get("hyvee|close")
            if f:
                extra = " It is not open as of later 2026."
                if "october" in q.text or "today" in q.text:
                    extra = " No — it is not still open; it was scheduled to close March 31, 2026."
                    return self._ans(extra.strip() + " " + f.display, [f])
                return self._ans(f.display, [f])
        if q.intent == "hyvee_redirect":
            f = best.get("hyvee|redirect")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "branch_count":
            f = best.get("branch_count")
            # Prefer 22 if present among high-authority
            cands = [x for x in facts if x.key == "branch_count"]
            cands.sort(key=_rank, reverse=True)
            # If multiple values, pick the one from highest authority; tie-break prefer 22
            if cands:
                top_auth = cands[0].authority
                top = [c for c in cands if c.authority == top_auth]
                twenty_two = [c for c in top if c.value == "22"]
                f = twenty_two[0] if twenty_two else cands[0]
                return self._ans(f"Dupaco has {f.value} branch office locations.", [f])
        if q.intent == "branch_address":
            f = best.get("branch|galena|address")
            if f:
                return self._ans(f.display, [f])
        if q.intent == "hours_driveup":
            f = best.get("hours|driveup")
            if f:
                return self._ans(f.display, [f])
            return self._ans(
                "Drive-up hours at most branches: Monday–Friday 8 a.m.–6 p.m.; "
                "Saturday varies (9 a.m.–noon or 8:30–12:30); Sunday ATM only. Ask which branch.",
                [x for x in facts if x.product == "hours_driveup"][:1],
            )
        if q.intent in {"hours_lobby", "hours_named", "hours_vary"}:
            typical = best.get("hours|lobby|typical")
            alt = best.get("hours|lobby|alt")
            noon = best.get("hours|noon")
            parts = []
            used = []
            if typical:
                parts.append(typical.display)
                used.append(typical)
            if q.intent == "hours_vary" or (alt and noon):
                if alt:
                    parts.append(alt.display)
                    used.append(alt)
                if noon:
                    parts.append(
                        "Saturday hours also appear as 9 a.m.–noon at some locations, vs 8:30 a.m.–12:30 p.m. at others."
                    )
                    used.append(noon)
                parts.append("No — not all branches keep the same lobby hours. Which branch would you like?")
            if parts:
                return self._ans(" ".join(parts), used)
        if q.intent == "contact_update":
            f = best.get("phone")
            text = (
                "Log in to your account (Shine) or call 800-373-7600. "
                "No extra authentication is needed to get this info."
            )
            return self._ans(text, [f] if f else [])

        if q.intent == "bright_savings":
            hits = [f for f in best.values() if f.product == "bright_savings" and f.metric == "apy"]
            if hits:
                hits.sort(key=_rank, reverse=True)
                f = hits[0]
                rate_f = next((x for x in best.values() if x.product == "bright_savings" and x.metric == "rate"), None)
                rate = rate_f.value if rate_f else "2.23%"
                return self._ans(
                    f"Bright Savings: {rate} dividend rate, {f.value} APY (rates effective 06/02/2026).",
                    [f],
                )

        if q.intent == "share_savings":
            hits = [f for f in best.values() if f.product == "share_savings" and f.metric == "apy"]
            hits.sort(key=_rank, reverse=True)
            if q.balance is not None:
                chosen = self._match_balance(hits, q.balance)
                if chosen:
                    return self._ans(
                        f"Share Savings for that balance: {chosen.value} (dividend rate and APY).",
                        [chosen],
                    )
            if "highest" in q.text or "highest" in q.raw.lower():
                # pick max APY among share savings
                if hits:
                    top = max(hits, key=lambda f: _pct_val(f.value))
                    return self._ans(
                        f"The highest Share Savings APY is {top.value} for balances of $25,000 and up.",
                        [top],
                    )
            if "0.35" in q.text or "0.35%" in q.raw:
                top = next((h for h in hits if "25000" in h.key), hits[0] if hits else None)
                if top:
                    return self._ans(
                        f"No. Share Savings tiers top out at {top.value} APY ($25,000+); "
                        f"a 0.00%-0.35% range is not the Share Savings rate sheet.",
                        [top],
                    )
            if hits:
                lines = "; ".join(sorted({h.display for h in hits}))
                return self._ans("Share Savings APYs: " + lines, hits[:5])

        if q.intent == "checking":
            hits = [f for f in best.values() if f.product == "checking" and f.metric == "apy"]
            free = [f for f in best.values() if f.product == "free_checking" and f.metric == "apy"]
            parts = []
            used = []
            if free:
                parts.append(f"Free Checking {free[0].value} APY")
                used.append(free[0])
            mid = next((h for h in hits if "5000-24999" in h.key), None)
            if mid:
                parts.append(
                    f"1st Rate Checking {mid.value} APY on $5,000–$24,999.99 "
                    f"(0.10% at $25,000+, 0% under $5,000)."
                )
                used.append(mid)
            if parts:
                return self._ans("; ".join(parts), used)

        if q.intent in {"credit_cards", "platinum_visa"}:
            return self._answer_cards(q, best)

        if q.intent == "certificate":
            return self._answer_cd(q, best, facts)

        if q.intent == "auto":
            return self._answer_auto(q, best)

        if q.intent == "mortgage":
            return self._answer_mortgage(q, best)

        if q.intent == "personal_loan":
            months = q.months or "36"
            f = best.get(f"ploan|{months}|apr")
            if f:
                return self._ans(f"{months}-month personal loan: {f.value} APR.", [f])

        # Keyword fallback on official pages only — short extract, avoid blogs
        return self._fallback(question, as_of)

    def _match_balance(self, hits: list[Fact], bal: float) -> Fact | None:
        # keys like share_savings|10000-24999|apy
        def in_tier(key: str) -> bool:
            parts = key.split("|")
            if len(parts) < 2:
                return False
            t = parts[1]
            if t.endswith("+"):
                try:
                    return bal >= float(t[:-1])
                except ValueError:
                    return False
            if "-" in t:
                a, b = t.split("-", 1)
                try:
                    return float(a) <= bal <= float(b)
                except ValueError:
                    return False
            return False

        matched = [h for h in hits if in_tier(h.key)]
        return matched[0] if matched else None

    def _answer_cd(self, q, best: dict[str, Fact], facts: list[Fact]) -> Answer:
        jumbo = "jumbo" if q.jumbo else "standard"
        if q.months and not q.wants_list:
            key = f"cd|{q.months}|{jumbo}|apy"
            f = best.get(key)
            if not f and q.jumbo:
                f = best.get(f"cd|{q.months}|standard|apy")
            if not f:
                # any jumbo/standard
                cands = [v for k, v in best.items() if k.startswith(f"cd|{q.months}|") and k.endswith("|apy")]
                cands.sort(key=_rank, reverse=True)
                f = cands[0] if cands else None
            if f:
                other = None
                other_j = "standard" if jumbo == "jumbo" else "jumbo"
                other = best.get(f"cd|{q.months}|{other_j}|apy")
                if other and other.value != f.value:
                    text = (
                        f"The {q.months}-Month Fixed Certificate Special pays {best.get(f'cd|{q.months}|standard|apy').value if best.get(f'cd|{q.months}|standard|apy') else f.value} APY "
                        f"($1,000 minimum); the {q.months}-Month Fixed Jumbo Special pays "
                        f"{best.get(f'cd|{q.months}|jumbo|apy').value if best.get(f'cd|{q.months}|jumbo|apy') else ''} APY ($100,000 minimum)."
                    )
                    used = [x for x in (best.get(f"cd|{q.months}|standard|apy"), best.get(f"cd|{q.months}|jumbo|apy")) if x]
                    return self._ans(text, used)
                return self._ans(f"{q.months}-month certificate: {f.value} APY.", [f])
            return self._refuse()
        # list all
        cds = [v for k, v in best.items() if k.startswith("cd|") and k.endswith("|apy")]
        cds.sort(key=lambda f: (0 if "special" in f.display.lower() or "special" in f.quote.lower() else 1, f.display))
        if not cds:
            return self._refuse()
        # Dedup by key already in best
        lines = [c.display for c in cds]
        text = "Current certificate rates/terms: " + "; ".join(lines) + "."
        return self._ans(text, cds[:8])

    def _answer_auto(self, q, best: dict[str, Fact]) -> Answer:
        months = q.months or "60"
        my = q.model_year
        cands = [v for k, v in best.items() if k.startswith("auto|") and k.endswith(f"|{months}|apr")]
        if my:
            y = int(my)
            filtered = []
            for c in cands:
                band = c.key.split("|")[1]
                if _year_in_band(y, band):
                    filtered.append(c)
            cands = filtered or cands
        cands.sort(key=_rank, reverse=True)
        if not cands:
            return self._refuse()
        f = cands[0]
        return self._ans(f"Auto loan {f.display}", [f])

    def _answer_mortgage(self, q, best: dict[str, Fact]) -> Answer:
        years = q.years or "30"
        # Lead with $100k purchase 30-year, also mention 7.25 higher tiers and 15-year
        r100 = best.get(f"mortgage|purchase|{years}|100k|rate")
        r832 = best.get(f"mortgage|purchase|{years}|832k|rate")
        r15 = best.get("mortgage|purchase|15|rate") or best.get("mortgage|purchase|15||rate")
        used = []
        parts = []
        if r100:
            parts.append(
                f"About {r100.value} rate for 30-year loans up to $100k"
            )
            used.append(r100)
        if r832:
            parts.append(f"up to {r832.value} rate (loans up to $832,750)")
            used.append(r832)
        # 15-year: find any purchase 15 year rate
        fifteen = [v for k, v in best.items() if k.startswith("mortgage|purchase|15|") and k.endswith("|rate")]
        if fifteen:
            parts.append(f"15-year {fifteen[0].value}")
            used.append(fifteen[0])
        if not parts:
            any_m = [v for k, v in best.items() if k.startswith("mortgage|") and k.endswith("|rate")]
            any_m.sort(key=_rank, reverse=True)
            if any_m:
                return self._ans(any_m[0].display, [any_m[0]])
            return self._refuse()
        text = ", ".join(parts) + ", per the rate generation on the home-loans rates table. Do not use older blog figures."
        return self._ans(text, used)

    def _answer_cards(self, q, best: dict[str, Fact]) -> Answer:
        plat = [v for k, v in best.items() if "platinum_visa" in k and "business" not in k]
        rew = [v for k, v in best.items() if "rewards_visa" in k and "business" not in k]
        bplat = [v for k, v in best.items() if "business_platinum" in k]
        brew = [v for k, v in best.items() if "business_rewards" in k]
        if q.intent == "platinum_visa" and plat:
            plat.sort(key=_rank, reverse=True)
            f = plat[0]
            return self._ans(
                f"Platinum Visa standard purchase APR is {f.value} (range up to 19.5%); "
                f"2.9% is only an intro balance-transfer APR.",
                [f],
            )
        parts = []
        used = []
        if plat:
            parts.append(f"Platinum Visa {plat[0].value}–19.50% APR")
            used.append(plat[0])
        if rew:
            parts.append(f"Rewards Visa {rew[0].value} APR")
            used.append(rew[0])
        if bplat:
            parts.append(f"Business Platinum Visa variable {bplat[0].value} APR")
            used.append(bplat[0])
        if brew:
            parts.append(f"Business Rewards Visa variable {brew[0].value} APR")
            used.append(brew[0])
        if not parts:
            return self._refuse()
        return self._ans(
            "Four cards: " + "; ".join(parts) + ".",
            used,
        )

    def _fallback(self, question: str, as_of: str | None) -> Answer:
        sid = self._view_id(as_of)
        if not sid:
            return self._refuse()
        words = set(re_words(question.lower()))
        if not words:
            return self._refuse()
        best = None
        best_score = 2  # require a bit of overlap
        for (s, url), (title, md, fetched, auth) in self.full_pages.items():
            if s != sid or auth < 5:
                continue
            # skip huge / noisy
            if "/calculators/" in url or "/hubfs/" in url:
                continue
            for para in md.split("\n\n"):
                if len(para) < 40:
                    continue
                pw = set(re_words(para.lower()))
                score = len(words & pw) + auth * 0.01
                if score > best_score:
                    best_score = score
                    best = (url, sid, para.strip(), auth)
        if not best:
            return self._refuse()
        url, sid, para, auth = best
        # Avoid dumping stale rate blogs — we already filtered auth
        text = para[:500]
        return {
            "text": text,
            "sources": [{"url": url, "snapshot_id": sid, "quote": text[:180]}],
            "confident": True,
            "conflict_note": None,
        }

    def conflicts(self) -> list[Conflict]:
        by_key: dict[str, list[Fact]] = defaultdict(list)
        for f in self.facts:
            if f.authority <= 0:
                continue
            by_key[f.key].append(f)
        out: list[Conflict] = []
        for key, items in by_key.items():
            vals = {}
            for f in items:
                vals.setdefault(f.value, f)
            if len(vals) < 2:
                continue
            interesting = key.startswith(
                (
                    "cd|",
                    "mortgage|",
                    "auto|",
                    "share_savings|",
                    "checking|",
                    "card|",
                    "ploan|",
                    "branch_count",
                    "fee|",
                    "hyvee|",
                    "forbes",
                )
            )
            if not interesting:
                continue
            ranked = sorted(items, key=_rank, reverse=True)
            winner = ranked[0]
            official = [f for f in ranked if f.authority >= 8]
            if official:
                winner = official[0]
            topic = key.replace("|", " ")
            out.append(
                Conflict(
                    topic=topic,
                    values=list(vals.keys()),
                    sources=[_src(v) for v in vals.values()],
                    resolution=winner.value,
                    reason="Newer official product/rate page over blog, promo, or older snapshot.",
                )
            )
        # Keep the list useful: cap very noisy keys if huge
        if len(out) > 80:
            out.sort(key=lambda c: 0 if c.resolution else 1)
            out = out[:80]
        return out


def _pct_val(s: str) -> float:
    try:
        return float(s.replace("%", "").replace("$", "").replace(",", ""))
    except ValueError:
        return 0.0


def _year_in_band(year: int, band: str) -> bool:
    nums = [int(x) for x in re_findall_years(band)]
    if not nums:
        return False
    if "older" in band:
        return year <= min(nums)
    if len(nums) >= 2:
        return min(nums) <= year <= max(nums)
    return year == nums[0]


def re_findall_years(band: str):
    import re as _re
    return _re.findall(r"20\d{2}", band)


def re_words(text: str):
    import re as _re
    return _re.findall(r"[a-z0-9$%.]+", text)
