"""Turn snapshot pages into structured facts with explicit qualifiers.

Everything here is derived from the page text: no product values, dates or
addresses are hard-coded. Each fact keeps the verbatim line it came from so
answers can cite it.
"""
from __future__ import annotations

import re
from dataclasses import replace
from urllib.parse import urlparse

from models import Fact, PageRec, Qual
from textutil import (
    LONG_DATE_RE,
    PCT_RE,
    money_value,
    norm_space,
    parse_date,
    strip_md,
)

# --------------------------------------------------------------------------
# Page classification and authority
# --------------------------------------------------------------------------

OFFICIAL_SECTIONS = {
    "personal", "business", "about", "connect", "online-and-mobile-banking", "contact",
    "careers", "insurance", "wealth", "disclosures", "mobile", "rates", "business-rates",
}
DOC_EXT = (".pdf", ".xls", ".xlsx", ".doc", ".docx", ".csv")

# Higher wins. Official product / rate pages are what the credit union maintains
# as the source of truth; marketing landing pages, learning articles, press
# releases and blogs repeat numbers that go stale; calculators show sample inputs.
AUTHORITY = {
    "official": 8,
    "home": 7,
    "landing": 4,
    "newsroom": 4,
    "learn": 3,
    "other": 3,
    "blog": 2,
    "document": 2,
    "archive": 1,
    "calculator": 1,
}


def normalize_url(url: str) -> str:
    p = urlparse(url if "://" in url else "https://" + url)
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host + p.path.rstrip("/").lower()


def classify_page(url: str, title: str = "") -> tuple[str, int]:
    p = urlparse(url if "://" in (url or "") else "https://" + (url or ""))
    path = p.path.lower().rstrip("/")
    segs = [s for s in path.split("/") if s]
    if "/hubfs/" in path + "/" or path.endswith(DOC_EXT):
        kind = "document"
    elif segs and segs[0] == "calculators":
        kind = "calculator"
    elif re.search(r"/(19|20)\d{2}/", path + "/") and "newsroom" not in segs:
        kind = "archive"
    elif "blog" in segs:
        kind = "blog"
    elif segs and segs[0] == "newsroom":
        kind = "newsroom"
    elif (segs and segs[0] == "learn") or "resources" in segs:
        kind = "learn"
    elif not segs:
        kind = "home"
    elif segs[0] in OFFICIAL_SECTIONS:
        kind = "official"
    elif len(segs) == 1:
        kind = "landing"
    else:
        kind = "other"
    return kind, AUTHORITY[kind]


def published_date(kind: str, markdown: str) -> str | None:
    if kind not in ("newsroom", "blog", "learn", "archive", "document"):
        return None
    head = (markdown or "")[:1500]
    m = LONG_DATE_RE.search(head)
    return parse_date(m.group(0)) if m else None


def make_page(url, title, markdown, snapshot_id, taken_on, fetched_at) -> PageRec:
    kind, auth = classify_page(url, title)
    return PageRec(
        url=url, title=title or "", markdown=markdown or "", snapshot_id=snapshot_id,
        taken_on=taken_on, fetched_at=fetched_at or taken_on, authority=auth, kind=kind,
        published=published_date(kind, markdown),
    )


# --------------------------------------------------------------------------
# Validity windows (effective / expiry)
# --------------------------------------------------------------------------

DATE_PAT = (
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
)
EFFECTIVE_RE = re.compile(r"\beffective(?:\s+as\s+of|\s+on|\s+starting)?\s*:?\s*" + DATE_PAT, re.I)
EXPIRY_RE = re.compile(
    r"\b(?:offer|promotion|promo|special|rate|sale)?\s*"
    r"(?:ended|ends|expired|expires|expiring|valid\s+(?:through|thru|until)|good\s+(?:through|thru|until)|"
    r"available\s+(?:through|thru|until)|must\s+be\s+opened\s+by|through|thru|until)\s+(?:on\s+)?" + DATE_PAT,
    re.I,
)
START_RE = re.compile(r"\b(?:starting|beginning|begins|starts|available\s+from)\s+(?:on\s+)?" + DATE_PAT, re.I)


def effective_in(text: str) -> str | None:
    m = EFFECTIVE_RE.search(text or "")
    return parse_date(m.group(1)) if m else None


def expiry_in(text: str) -> str | None:
    """Expiry date stated in text. Only promotional wording counts as expiry."""
    for m in EXPIRY_RE.finditer(text or ""):
        word = m.group(0).lower()
        bare = re.match(r"\s*(through|thru|until)\b", word)
        if bare and not re.search(r"offer|promo|special|limited|sale|rate", (text or "").lower()):
            continue
        d = parse_date(m.group(1))
        if d:
            return d
    return None


def start_in(text: str) -> str | None:
    m = START_RE.search(text or "")
    return parse_date(m.group(1)) if m else None


def span_valid_on(text: str, day: str) -> bool:
    """Whether a single claim unit (claim + its bound dates) is in force on ``day``.

    Undated text is treated as valid. Callers must pass one claim unit — not a
    whole multi-offer paragraph — because the first date in a mixed span is not
    authoritative for every claim.
    """
    if not text or not day:
        return True
    eff = effective_in(text) or start_in(text)
    exp = expiry_in(text)
    if eff and eff > day:
        return False
    if exp and exp < day:
        return False
    return True


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_OFFERISH_RE = re.compile(
    r"\b(?:bonus|promotion|promo(?:tion)?|reward|special offer|\boffer\b)\b|\$\s?\d",
    re.I,
)


def _is_validity_meta(sentence: str) -> bool:
    """True when the sentence mainly states an effective/expiry window."""
    if not (expiry_in(sentence) or effective_in(sentence) or start_in(sentence)):
        return False
    # strip date tokens so "Offer ended 2026-08-01" counts as short meta
    stripped = re.sub(
        r"\b(?:20\d{2}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/20\d{2}|"
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}"
        r"(?:st|nd|rd|th)?,?\s+20\d{2})\b",
        " ",
        sentence,
        flags=re.I,
    )
    words = re.findall(r"[a-zA-Z]+", stripped)
    return len(words) <= 8


def _is_offerish(sentence: str) -> bool:
    return bool(_OFFERISH_RE.search(sentence or ""))


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s*\n+\s*", " ", text or "").strip()
    if not flat:
        return []
    return [s.strip() for s in _SENT_SPLIT.split(flat) if s.strip()]


def iter_sections(markdown: str) -> list[tuple[str, str]]:
    """Split markdown into (heading, body) sections; body keeps paragraph breaks.

    Validity meta binds only within a section — an expired promo under one
    heading does not invalidate copy under the next.
    """
    heading = ""
    buf: list[str] = []
    out: list[tuple[str, str]] = []

    def flush():
        body = "\n".join(buf).strip()
        if heading or body:
            out.append((heading, body))

    for line in (markdown or "").splitlines():
        m = _HEADING_RE.match(line.strip())
        if m:
            flush()
            heading = strip_md(m.group(2))
            buf = []
        else:
            buf.append(line)
    flush()
    return out or [("", markdown or "")]


def _pure_validity_meta(sentence: str) -> bool:
    """Validity window sentence that is not itself the promotional claim."""
    if not _is_validity_meta(sentence):
        return False
    # "Offer ended 2026-08-01" is meta; "Get a $500 bonus… Offer ended …" is a claim
    if re.search(r"\b(?:bonus|reward|get a|take out)\b|\$\s?\d", sentence, re.I):
        return False
    return True


def _unit_from_claim(claim: str, meta: list[str], kind: str) -> dict:
    lead = [m for m in meta if (start_in(m) or effective_in(m)) and not expiry_in(m)]
    trail = [m for m in meta if m not in lead]
    ordered = lead + [claim] + trail
    window_src = " ".join(ordered)
    return {
        "kind": kind,
        "claim": claim,
        "text": norm_space(" ".join(ordered)),
        "effective": effective_in(window_src) or start_in(window_src),
        "expires": expiry_in(window_src),
        "meta": list(meta),
        "closed": bool(trail) or kind != "offer",
    }


def claim_units(text: str) -> list[dict]:
    """Decompose text into claim units, each with its own validity window.

    Leading meta ("Offer ended …") attaches to the next offerish claim; trailing
    meta attaches to the previous one. Multiple offers in one paragraph become
    separate units so one live window cannot validate a later expired offer.
    """
    sents = _sentences(text)
    if not sents:
        return []
    units: list[dict] = []
    pending_meta: list[str] = []
    i = 0
    while i < len(sents):
        s = sents[i]
        if _pure_validity_meta(s):
            if units and units[-1].get("kind") == "offer" and not units[-1].get("closed"):
                prev = units[-1]
                units[-1] = _unit_from_claim(prev["claim"], prev["meta"] + [s], "offer")
            else:
                pending_meta.append(s)
            i += 1
            continue

        kind = "offer" if _is_offerish(s) else "plain"
        meta = list(pending_meta)
        pending_meta = []
        j = i + 1
        while j < len(sents) and _pure_validity_meta(sents[j]):
            meta.append(sents[j])
            j += 1
        units.append(_unit_from_claim(s, meta, kind))
        i = j
    return units


def unit_valid_on(unit: dict, day: str) -> bool:
    if not day:
        return True
    if unit.get("effective") and unit["effective"] > day:
        return False
    if unit.get("expires") and unit["expires"] < day:
        return False
    return True


def live_text(text: str, day: str) -> str | None:
    """Return only claim units that are in force on ``day``.

    Each offer/claim is evaluated with its own bound validity window. An expired
    offer and the statement that invalidates it are dropped together. Undated
    non-offer copy stays. Returns None when nothing remains live.
    """
    if not text:
        return None
    units = claim_units(text)
    if not units:
        return text if span_valid_on(text, day) else None
    kept = [u["text"] for u in units if unit_valid_on(u, day)]
    if not kept:
        return None
    return norm_space(" ".join(kept))


def live_sections(markdown: str, day: str) -> list[tuple[str, str]]:
    """Live text per markdown section on ``day``; skips fully expired sections."""
    out = []
    for heading, body in iter_sections(markdown):
        if not body.strip():
            continue
        live = live_text(body, day)
        if live:
            out.append((heading, live))
    return out


def section_containing(markdown: str, needle: str) -> tuple[str, str] | None:
    """Return (heading, body) of the section that contains ``needle`` text."""
    if not needle:
        return None
    key = norm_space(strip_md(needle))[:80]
    for heading, body in iter_sections(markdown):
        if key and key in norm_space(strip_md(body)):
            return heading, body
    return None


# --------------------------------------------------------------------------
# Markdown tables with captions
# --------------------------------------------------------------------------

SEP_LINE_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


class Table:
    __slots__ = ("header", "rows", "caption", "heading", "after", "start")

    def __init__(self, header, rows, caption, heading, after, start):
        self.header = header
        self.rows = rows          # list of (raw_line, cells)
        self.caption = caption
        self.heading = heading
        self.after = after        # text between this table and the next one (footnotes)
        self.start = start


def parse_tables(md: str) -> list[Table]:
    lines = (md or "").splitlines()
    tables: list[Table] = []
    heading = ""
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.lstrip().startswith("#"):
            heading = strip_md(line)
        if line.strip().startswith("|") and i + 1 < n and SEP_LINE_RE.match(lines[i + 1]):
            caption = ""
            # nearest text line above (crawls often leave runs of blank lines);
            # a table directly above means this one has no caption of its own
            for j in range(i - 1, max(-1, i - 30), -1):
                t = lines[j].strip()
                if not t or t in ("---", "* * *"):
                    continue
                if not t.startswith("|"):
                    caption = strip_md(t)
                break
            header = _cells(line)
            rows = []
            k = i + 2
            while k < n and lines[k].strip().startswith("|"):
                if not SEP_LINE_RE.match(lines[k]):
                    rows.append((lines[k].strip(), _cells(lines[k])))
                k += 1
            after_lines = []
            m = k
            while m < n and m < k + 14 and not lines[m].strip().startswith("|"):
                after_lines.append(lines[m])
                m += 1
            tables.append(Table(header, rows, caption, heading, "\n".join(after_lines), i))
            i = k
            continue
        i += 1
    return tables


# --------------------------------------------------------------------------
# Products, qualifiers and values
# --------------------------------------------------------------------------

PRODUCT_PATTERNS: list[tuple[str, re.Pattern]] = [
    (p, re.compile(rx, re.I))
    for p, rx in [
        ("mortgage_relief", r"rate relief"),
        ("achieve_money_market", r"achieve money market"),
        ("money_market", r"money market|investor'?s choice"),
        ("high_yield_savings", r"high[- ]yield"),
        ("bright_savings", r"bright savings"),
        ("launchpad_savings", r"launchpad"),
        ("you_name_it_savings", r"you[- ]name[- ]it"),
        ("holiday_club", r"holiday club"),
        ("health_savings", r"health savings|\bhsa\b"),
        ("share_savings", r"share savings|regular savings"),
        ("first_rate_checking", r"(?:1st|first) rate checking"),
        ("free_checking", r"free checking"),
        ("checking", r"checking"),
        ("heloc", r"\bheloc\b|home equity line"),
        ("home_equity_loan", r"home equity loan"),
        ("home_improvement_loan", r"home improvement"),
        ("powersport_loan", r"\batv\b|snowmobile|jet ski"),
        ("boat_rv_loan", r"\bboat\b|\brv\b"),
        ("auto_loan", r"\bauto\b|motorcycle|vehicle"),
        ("personal_loan", r"personal loan"),
        ("student_loan", r"student loan"),
        ("mortgage", r"mortgage|purchase:|refinance:|conventional|home loan|-year fixed|year fixed"),
        ("platinum_visa", r"platinum visa"),
        ("rewards_visa", r"rewards visa"),
        ("certificate", r"certificate|term[- ]share|\bira\b|\biras\b|\bcd\b|\bcds\b"),
    ]
]
DEPOSIT_PRODUCTS = {
    "achieve_money_market", "money_market", "high_yield_savings", "bright_savings",
    "launchpad_savings", "you_name_it_savings", "holiday_club", "health_savings",
    "share_savings", "first_rate_checking", "free_checking", "checking", "certificate",
    "ira_savings",
}
DEPOSIT_METRICS = {"dividend_rate", "apy"}
CARD_PRODUCTS = {"platinum_visa", "rewards_visa"}
LOAN_PRODUCTS = {
    "mortgage", "mortgage_relief", "heloc", "home_equity_loan", "home_improvement_loan",
    "powersport_loan", "boat_rv_loan", "auto_loan", "personal_loan", "student_loan",
}

PRODUCT_NAMES = {
    "mortgage_relief": "Mortgage Rate Relief Program",
    "achieve_money_market": "Achieve Money Market",
    "money_market": "Investor's Choice Money Market",
    "high_yield_savings": "High-Yield Savings",
    "bright_savings": "Bright Savings",
    "launchpad_savings": "Launchpad Savings",
    "you_name_it_savings": "You Name It Savings",
    "holiday_club": "Holiday Club",
    "health_savings": "Health Savings Account",
    "share_savings": "Share Savings",
    "first_rate_checking": "1st Rate Checking",
    "free_checking": "Free Checking",
    "checking": "Checking",
    "heloc": "Home Equity Line of Credit",
    "home_equity_loan": "Home Equity Loan",
    "home_improvement_loan": "Home Improvement Loan",
    "powersport_loan": "ATV, Snowmobile & Jet Ski Loan",
    "boat_rv_loan": "Boat & RV Loan",
    "auto_loan": "Auto & Motorcycle Loan",
    "personal_loan": "Personal Loan",
    "student_loan": "Student Loan",
    "mortgage": "Mortgage",
    "platinum_visa": "Platinum Visa",
    "rewards_visa": "Rewards Visa",
    "certificate": "Certificate",
    "ira_savings": "Variable IRA",
    "fee": "Fee",
}


def detect_product(*texts: str) -> str | None:
    for t in texts:
        if not t:
            continue
        for name, rx in PRODUCT_PATTERNS:
            if rx.search(t):
                return name
    return None


TERM_RE = re.compile(r"(\d{1,3})\s*[- ]?\s*(months?|mos?\.?|mo\b|years?|yrs?\b|yr\b)(?![a-z])", re.I)


def term_months(text: str) -> int | None:
    m = TERM_RE.search(text or "")
    if not m:
        return None
    n = int(m.group(1))
    return n * 12 if m.group(2).lower().startswith("y") else n


YEAR_BAND_RE = re.compile(r"((?:19|20)\d{2})\s*[-–—]\s*((?:19|20)?\d{2})(?!\d)")
YEAR_ONE_RE = re.compile(r"((?:19|20)\d{2})(?!\d)")


def model_years(text: str) -> tuple[int | None, int | None] | None:
    t = text or ""
    if not re.search(r"model\s*year|\bmy\b", t, re.I):
        return None
    m = YEAR_BAND_RE.search(t)
    if m:
        a = int(m.group(1))
        b_raw = m.group(2)
        b = int(b_raw) if len(b_raw) == 4 else (a // 100) * 100 + int(b_raw)
        lo, hi = sorted((a, b))
        return lo, hi
    m = YEAR_ONE_RE.search(t)
    if m:
        y = int(m.group(1))
        if re.search(r"older|prior|earlier|before", t, re.I):
            return None, y
        if re.search(r"newer|later|after", t, re.I):
            return y, None
        return y, y
    return None


MONEY_TOKEN_RE = re.compile(r"\$?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m)?(?![\d%])", re.I)
DOLLAR_RANGE_RE = re.compile(
    r"\$\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m)?(?![\d%])"
    r"(?:\s*(?:-|–|—|to)\s*\$?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m)?(?![\d%]))?",
    re.I,
)


def _upper(num: str, val: float) -> float:
    """$24,999 -> 24999.99 so whole-dollar tier tops leave no gap before the next tier."""
    if "." not in num and num.replace(",", "").endswith("9"):
        return val + 0.99
    return val


def money_range(text: str) -> tuple[float | None, float | None] | None:
    """Parse a balance / amount tier label. Returns inclusive (lo, hi)."""
    t = strip_md(text or "")
    if not t or t in ("—", "-", "–", "N/A", "None"):
        return None
    if "$" in t:
        m = DOLLAR_RANGE_RE.search(t)
        nums = [(m.group(1), money_value(m.group(1), m.group(2)))]
        if m.group(3):
            nums.append((m.group(3), money_value(m.group(3), m.group(4))))
    elif re.search(r"\d[\d,]{3,}", t) and not term_months(t):
        nums = [(m.group(1), money_value(m.group(1), m.group(2))) for m in MONEY_TOKEN_RE.finditer(t)
                if re.search(r"\d", m.group(1)) and not re.fullmatch(r"(19|20)\d{2}", m.group(1))]
    else:
        return None
    if not nums:
        return None
    low = t.lower()
    if re.search(r"or less|or under|and under|and below|up to|maximum|max\.?\b", low) and len(nums) == 1:
        return None, nums[0][1]
    if re.search(r"\bunder\b|less than|below", low) and len(nums) == 1:
        return None, nums[0][1] - 0.01
    if re.search(r"\+|and up|and over|and above|or more|over|minimum|at least", low) and len(nums) == 1:
        return nums[0][1], None
    if len(nums) >= 2:
        lo = nums[0][1]
        hi_num, hi = nums[1]
        if hi < lo and "," not in hi_num and hi < 1000 <= lo:
            hi *= 1000
        return lo, _upper(hi_num, hi)
    return nums[0][1], nums[0][1]


def pct_cell(text: str) -> tuple[float, str, float | None] | None:
    """'4.20%1' -> (4.20, '4.20%', None); '12.50% – 19.50%2' -> (12.5, '12.50% – 19.50%', 19.5)."""
    t = strip_md(text or "")
    ms = list(PCT_RE.finditer(t))
    if not ms:
        return None
    lo = float(ms[0].group(1))
    if len(ms) >= 2 and re.search(r"%\s*(?:[–—-]|to)\s*\d", t):
        hi = float(ms[1].group(1))
        return lo, f"{ms[0].group(1)}% – {ms[1].group(1)}%", hi
    return lo, ms[0].group(1) + "%", None


def _metric_for_header(h: str) -> str | None:
    hl = h.lower()
    if "apy" in hl or "yield" in hl:
        return "apy"
    if "dividend" in hl:
        return "dividend_rate"
    if "apr" in hl or "annual percentage rate" in hl:
        return "apr"
    if re.fullmatch(r"\s*(interest\s+)?rate\s*\d?\s*", hl) or hl.strip() in ("rate", "interest rate"):
        return "interest_rate"
    return None


def _cell_metric(cell: str) -> str | None:
    c = cell.lower()
    if re.search(r"%\s*apr|\bapr\b", c):
        return "apr"
    if re.search(r"%\s*apy|\bapy\b", c):
        return "apy"
    return None


def _context_for_header(h: str) -> str | None:
    hl = h.lower()
    if "after promo" in hl:
        return "after promotional period"
    m = re.search(r"(1st|first)\s+(\d+)\s+months?", hl)
    if m:
        return f"first {m.group(2)} months"
    return None


def _segment(*texts: str) -> str:
    return "business" if any("business" in (t or "").lower() for t in texts) else "personal"


def _wrapper(*texts: str) -> str | None:
    joined = " ".join(t or "" for t in texts).lower()
    if "roth" in joined:
        return "roth"
    if "traditional" in joined:
        return "traditional"
    if re.search(r"\bira\b|\biras\b", joined):
        return "ira"
    return None


def _clean_label(s: str) -> str:
    return norm_space(re.sub(r"\\\*|\*+", "", strip_md(s))).strip(" :")


def _row_label(cells: list[str]) -> str:
    return _clean_label(cells[0]) if cells else ""


def table_facts(page: PageRec, table: Table) -> list[Fact]:
    header = [strip_md(h) for h in table.header]
    roles = []
    for h in header:
        hl = h.lower()
        if any(k in hl for k in ("payment", "points", "min. to open", "min to open", "vin", "mileage", "bid")):
            roles.append("ignore")
        elif "min. to earn" in hl or "min to earn" in hl:
            roles.append("min_earn")
        elif "min. balance" in hl or "minimum balance" in hl:
            roles.append("bal_min")
        elif "max. balance" in hl or "maximum balance" in hl:
            roles.append("bal_max")
        elif "loan amount" in hl:
            roles.append("amount")
        elif "balance" in hl or "tier" in hl:
            roles.append("balance")
        elif hl.startswith("term"):
            roles.append("term")
        elif _metric_for_header(h):
            roles.append("metric")
        else:
            roles.append("label")
    if "metric" not in roles:
        return []

    effective = effective_in(table.after) or effective_in(table.caption)
    expires = expiry_in(table.after) or expiry_in(table.caption)
    started = start_in(table.caption)
    if started and (not effective or started > effective):
        effective = started

    facts: list[Fact] = []
    for raw, cells in table.rows:
        if not cells or not any(PCT_RE.search(c) for c in cells):
            continue
        label = _row_label(cells)
        label_l = label.lower()
        product = (
            detect_product(label)
            or detect_product(table.caption)
            or detect_product(" ".join(header))
            or detect_product(table.heading)
            or detect_product(page.title)
            # "Model Year" rows with no product named anywhere are vehicle loans
            or ("auto_loan" if re.search(r"model\s+year", label, re.I) else None)
        )
        if product is None:
            continue
        seg = _segment(label, table.caption, urlparse(page.url).path)
        wrapper = _wrapper(label, " ".join(header), table.caption) if product == "certificate" else None
        row_text = " ".join(cells)
        tm = None
        years = None
        bal = None
        amt = None
        min_earn = None
        for role, cell in zip(roles, cells):
            if role == "term":
                tm = tm or term_months(cell)
                r = money_range(cell)
                if r and product in LOAN_PRODUCTS:
                    amt = amt or r
            elif role in ("balance", "bal_min", "bal_max", "amount", "min_earn"):
                if term_months(cell) is not None and not money_range(cell):
                    tm = tm or term_months(cell)
                    continue
                if role == "min_earn":
                    r = money_range(cell)
                    min_earn = r[0] if r and r[0] is not None else min_earn
                elif role == "bal_min":
                    r = money_range(cell)
                    if r:
                        bal = (r[0], bal[1] if bal else None)
                elif role == "bal_max":
                    r = money_range(cell)
                    if r:
                        bal = (bal[0] if bal else None, r[1] if r[1] is not None else r[0])
                elif role == "amount":
                    amt = money_range(cell) or amt
                else:
                    bal = money_range(cell) or bal
            elif role == "label":
                years = years or model_years(cell)
                if tm is None:
                    tm = term_months(cell)
                r = money_range(re.sub(r"(?i)model\s*year\s*\d{4}(\s*[-–]\s*\d{2,4})?", "", cell))
                if r and not years:
                    if product in LOAN_PRODUCTS:
                        amt = amt or r
                    else:
                        bal = bal or r
        if years is None:
            years = model_years(row_text)
        if product == "certificate" and tm is None:
            product = "ira_savings" if wrapper else product
            if product == "certificate":
                continue
        purpose = None
        context = None
        if product in ("mortgage", "mortgage_relief"):
            cap_l = (table.caption + " " + label).lower()
            if "refinanc" in cap_l:
                purpose = "refinance"
            elif "purchase" in cap_l:
                purpose = "purchase"
            if "equity" in table.caption.lower():
                context = "home equity refinance"
        jumbo = "jumbo" in label_l
        special = "special" in label_l or "special" in table.caption.lower()
        detail_cells = [_clean_label(c) for r, c in zip(roles, cells) if r in ("label", "term", "balance", "amount")]
        detail = ", ".join(c for c in detail_cells if c and c not in ("—", "-") and not PCT_RE.search(c))
        if not detail_cells or not detail_cells[0] or not detect_product(detail):
            prefix = table.caption if detect_product(table.caption) else PRODUCT_NAMES.get(product, "")
            if prefix and prefix.lower() not in detail.lower():
                detail = f"{prefix}: {detail}" if detail else prefix
        for role, h, cell in zip(roles, header, cells):
            if role != "metric" and not (role in ("balance", "label") and _cell_metric(cell) and PCT_RE.search(cell)):
                continue
            pv = pct_cell(cell)
            if not pv:
                continue
            metric = _cell_metric(cell) or _metric_for_header(h)
            if metric is None:
                continue
            if product in CARD_PRODUCTS and re.search(r"intro|balance transfer", label_l):
                metric = "intro_apr"
            # a deposit product quoted as an APR (or a loan as an APY) means the product
            # guess is wrong, e.g. an uncaptioned loan table on a checking page
            if (product in DEPOSIT_PRODUCTS) != (metric in DEPOSIT_METRICS):
                continue
            ctx = _context_for_header(h) or context
            q = Qual(
                segment=seg, wrapper=wrapper, term_months=tm, jumbo=jumbo,
                special=special and product == "certificate",
                purpose=purpose, context=ctx,
                year_lo=years[0] if years else None, year_hi=years[1] if years else None,
                bal_lo=bal[0] if bal else None, bal_hi=bal[1] if bal else None,
                amt_lo=amt[0] if amt else None, amt_hi=amt[1] if amt else None,
            )
            facts.append(Fact(
                product=product, metric=metric, qual=q, value=pv[0], display=pv[1],
                label=label or table.caption, quote=raw, url=page.url,
                snapshot_id=page.snapshot_id, taken_on=page.taken_on, fetched_at=page.fetched_at,
                authority=page.authority, page_kind=page.kind, value_hi=pv[2], detail=detail,
                effective=effective, expires=expires, min_earn=min_earn,
            ))
    return _ladder_amounts(facts)


def _ladder_amounts(facts: list[Fact]) -> list[Fact]:
    """'$300,000 or less' rows in one table form a ladder: (200k, 300k]."""
    groups: dict[tuple, list[int]] = {}
    for i, f in enumerate(facts):
        if f.qual.amt_lo is None and f.qual.amt_hi is not None:
            key = (f.product, f.metric, f.qual.purpose, f.qual.context, f.qual.term_months, f.qual.segment)
            groups.setdefault(key, []).append(i)
    out = list(facts)
    for idxs in groups.values():
        caps = sorted({facts[i].qual.amt_hi for i in idxs})
        for i in idxs:
            cap = facts[i].qual.amt_hi
            lower = [c for c in caps if c < cap]
            lo = round(max(lower) + 0.01, 2) if lower else 0.0
            out[i] = replace(facts[i], qual=replace(facts[i].qual, amt_lo=lo))
    return out


# --------------------------------------------------------------------------
# Prose facts
# --------------------------------------------------------------------------

PROSE_RATE_RE = re.compile(
    r"(?P<pre>[^\n%]{0,160}?)(?P<pct>\d{1,2}(?:\.\d+)?%(?:\s*[–—-]\s*\d{1,2}(?:\.\d+)?%)?)\s*(?P<post>[^\n]{0,60})",
)
FEE_LINE_RE = re.compile(r"^(?P<label>[^\n:$|]{3,90}?\bfee\b[^\n:$|]{0,40}?)\s*[:\-–]\s*\$\s*(?P<amt>\d[\d,]*(?:\.\d{2})?)", re.I)


def prose_facts(page: PageRec) -> list[Fact]:
    facts: list[Fact] = []
    heading = ""
    for raw in page.markdown.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            heading = strip_md(line)
            continue
        if line.startswith("|") or len(line) > 400:
            continue
        clean = strip_md(line)
        fm = FEE_LINE_RE.match(clean)
        if fm:
            amt = float(fm.group("amt").replace(",", ""))
            label = norm_space(fm.group("label"))
            facts.append(Fact(
                product="fee", metric="fee", qual=Qual(context=label.lower()), value=amt,
                display=f"${fm.group('amt')}", label=label, detail=label, quote=line, url=page.url,
                snapshot_id=page.snapshot_id, taken_on=page.taken_on, fetched_at=page.fetched_at,
                authority=page.authority, page_kind=page.kind,
                effective=effective_in(clean), expires=expiry_in(clean),
            ))
            continue
        pcts = PCT_RE.findall(clean)
        if not pcts or len(pcts) > 2:
            continue
        m = PROSE_RATE_RE.search(clean)
        if not m:
            continue
        around = clean
        metric = None
        post = m.group("post").lower()
        pre = m.group("pre").lower()
        if re.match(r"\s*(intro\s+)?apr\b", post) or re.search(r"\bapr\b[:\s]*$", pre):
            metric = "intro_apr" if "intro" in (pre + post) else "apr"
        elif re.match(r"\s*apy\b", post) or re.search(r"\bapy\b[:\s]*$", pre):
            metric = "apy"
        elif re.search(r"dividend rate[:\s]*$", pre):
            metric = "dividend_rate"
        if metric is None:
            continue
        product = detect_product(pre)
        if product is None and page.authority >= AUTHORITY["official"]:
            product = detect_product(heading)
        if product is None:
            continue
        tm = term_months(pre)
        if product == "certificate" and tm is None:
            continue
        if product in DEPOSIT_PRODUCTS and metric not in ("apy", "dividend_rate"):
            continue
        if product in LOAN_PRODUCTS | CARD_PRODUCTS and metric not in ("apr", "intro_apr"):
            continue
        if product in CARD_PRODUCTS and metric == "intro_apr" and tm:
            ctx = f"intro {tm} months"
        else:
            ctx = None
        pv = pct_cell(m.group("pct"))
        if not pv:
            continue
        q = Qual(
            segment=_segment(pre, heading if product in CARD_PRODUCTS else ""),
            term_months=tm if product not in CARD_PRODUCTS else None,
            jumbo="jumbo" in pre, special="special" in pre and product == "certificate",
            context=ctx,
        )
        name = PRODUCT_NAMES.get(product, product)
        if product == "certificate":
            name = f"{tm}-month {'jumbo ' if q.jumbo else ''}certificate"
        facts.append(Fact(
            product=product, metric=metric, qual=q, value=pv[0], display=pv[1],
            label=norm_space(m.group("pre"))[-80:] or heading, quote=line, url=page.url,
            snapshot_id=page.snapshot_id, taken_on=page.taken_on, fetched_at=page.fetched_at,
            authority=page.authority, page_kind=page.kind, value_hi=pv[2],
            detail=("Business " if q.segment == "business" and "business" not in name.lower() else "") + name,
            effective=effective_in(around), expires=expiry_in(around),
        ))
    return facts


# --------------------------------------------------------------------------
# Non-rate structured evidence
# --------------------------------------------------------------------------

DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*"
SCHEDULE_LINE_RE = re.compile(rf"^\s*\**\s*({DAY}(?:\s*[-–—]\s*{DAY})?)\s*:\s*(.+?)\s*$", re.I)
HOURS_LABEL_RE = re.compile(r"^\s*\**\s*(lobby|drive[- ]?up|drive[- ]?thru|drive[- ]?through)\s*(?:hours)?\s*\**\s*:?\s*(.*)$", re.I)
BRANCH_NAME_RES = [
    re.compile(r"(?:phone number for|for) the ([A-Z][\w.'’ -]{1,40}?) (?:branch|Branch|learning lab|Learning Lab)\b"),
    re.compile(r"The ([A-Z][\w.'’ -]{1,40}?) (?:Dupaco )?(?:branch|Branch) is located"),
    re.compile(r"\b([A-Z][\w.'’-]+(?: [A-Z][\w.'’-]+){0,3}) (?:branch|Branch|Learning Lab)\b"),
]


def _norm_time(s: str) -> str:
    s = s.replace("—", "–").replace(" - ", "–")
    s = re.sub(r"(?<=[\dm.])\s*-\s*(?=\d|noon)", "–", s)
    return norm_space(s)


def hours_facts(page: PageRec) -> list[Fact]:
    """Lobby / drive-up schedules printed as day-range: time lines under a label."""
    lines = page.markdown.splitlines()
    facts: list[Fact] = []
    i = 0
    while i < len(lines):
        m = HOURS_LABEL_RE.match(strip_md(lines[i]) if lines[i].strip() else "")
        if not m:
            i += 1
            continue
        kind = "lobby" if m.group(1).lower().startswith("lobby") else "drive_up"
        sched: list[str] = []
        raw_lines: list[str] = []
        rest = m.group(2).strip()
        if rest:
            sm = SCHEDULE_LINE_RE.match(rest)
            if sm:
                sched.append(f"{sm.group(1)}: {_norm_time(sm.group(2))}")
                raw_lines.append(lines[i].strip())
        j = i + 1
        while j < len(lines) and j < i + 14:
            t = strip_md(lines[j])
            if not t:
                j += 1
                continue
            if HOURS_LABEL_RE.match(t):
                break
            sm = SCHEDULE_LINE_RE.match(t)
            if not sm:
                break
            sched.append(f"{sm.group(1)}: {_norm_time(sm.group(2))}")
            raw_lines.append(lines[j].strip())
            j += 1
        if sched:
            context = page.markdown[max(0, page.markdown.find(raw_lines[0]) - 900): page.markdown.find(raw_lines[0])]
            branch = _branch_name(context, page.title)
            facts.append(Fact(
                product="hours", metric=kind, qual=Qual(context=(branch or "").lower() or None),
                value=float(len(sched)), display="; ".join(sched), label=branch or page.title,
                quote=" ".join([lines[i].strip()] + raw_lines if not rest else raw_lines),
                url=page.url, snapshot_id=page.snapshot_id, taken_on=page.taken_on,
                fetched_at=page.fetched_at, authority=page.authority, page_kind=page.kind,
                effective=page.published,
            ))
        i = max(j, i + 1)
    return facts


def _branch_name(context: str, title: str) -> str | None:
    for rx in BRANCH_NAME_RES:
        for found in reversed(rx.findall(context)):
            name = norm_space(found)
            name = re.sub(r"^(?:the|Dupaco|Dupaco’s|Dupaco's)\s+", "", name)
            if re.search(r"president|manager|officer|director|vice|assistant|avp|svp", name, re.I):
                continue
            if name and name.lower() not in ("dupaco", "the", "newest", "new"):
                return name
    m = re.search(r"([A-Z][\w.'’-]+(?: [A-Z][\w.'’-]+){0,3}) (?:branch|Branch|Learning Lab)", title or "")
    return norm_space(m.group(1)) if m else None


COUNT_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
BRANCH_COUNT_RE = re.compile(
    r"\b(\d{1,3}|" + "|".join(COUNT_WORDS) + r")\s+(?:full[- ]service\s+)?(?:branch(?:es)?(?:\s+office)?(?:\s+locations?)?|branch offices)\b",
    re.I,
)
ROUTING_RE = re.compile(r"routing(?:\s+and\s+transit)?\s*(?:number|no\.?|#)?[^0-9\n]{0,60}?\b(\d{9})\b|\bABA\s+(?:routing\s+)?(?:number|no\.?)?[^0-9\n]{0,30}\b(\d{9})\b", re.I)
ADDRESS_RE = re.compile(
    r"\b(\d{2,6}\s+(?:[NSEW]\.?\s+)?[A-Z0-9][\w.'’]*(?:\s+[A-Z0-9][\w.'’]*){0,4}\s+"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Ln|Lane|Dr|Drive|Blvd|Boulevard|Hwy|Highway|Pkwy|Parkway|Way|Ct|Court|Pl|Place|Cir|Circle|Trl|Trail|Sq|Square)\b\.?"
    r"(?:\s+\d{1,4})?,?\s+[A-Z][\w.' ]{1,30},\s*(?:IA|IL|WI|Iowa|Illinois|Wisconsin),?\s*\d{5}(?:-\d{4})?)"
)
CLOSURE_RE = re.compile(
    r"([^.\n]{0,160}?\b(?:will\s+(?:permanently\s+)?close|closed|closing|will\s+be\s+closed|closes)\b[^.\n]{0,80}?"
    + DATE_PAT + r"[^.\n]{0,80}\.?)",
    re.I,
)


def misc_facts(page: PageRec) -> list[Fact]:
    md = page.markdown
    out: list[Fact] = []

    def add(product, metric, value, display, quote, label="", qual=Qual(), effective=None):
        out.append(Fact(
            product=product, metric=metric, qual=qual, value=value, display=display,
            label=label, quote=norm_space(quote)[:400], url=page.url,
            snapshot_id=page.snapshot_id, taken_on=page.taken_on, fetched_at=page.fetched_at,
            authority=page.authority, page_kind=page.kind,
            effective=effective or page.published,
        ))

    for m in ROUTING_RE.finditer(md):
        num = m.group(1) or m.group(2)
        line = _line_at(md, m.start())
        add("routing_number", "number", float(num), num, line)

    for m in BRANCH_COUNT_RE.finditer(md):
        raw = m.group(1).lower()
        n = int(raw) if raw.isdigit() else COUNT_WORDS[raw]
        sent = _sentence_at(md, m.start())
        lead = md[max(0, m.start() - 40): m.start()]
        # a total for Dupaco, not a delta ("adding two branch locations") or another institution
        if not re.search(r"(?:\b(?:has|have|operates|operating|across|employees and)|dupaco[’']s)\s+"
                         r"(?:(?:over|more than|nearly|about|almost|now|a total of)\s+)?$", lead, re.I):
            continue
        if not (re.search(r"\bdupaco\b", sent, re.I) or re.match(r"\s*it has\b", sent, re.I)):
            continue
        if n < 2:
            continue
        add("branch_count", "count", float(n), str(n), sent)

    for m in ADDRESS_RE.finditer(md):
        addr = norm_space(m.group(1))
        before = md[max(0, m.start() - 160): m.start()]
        heading = ""
        for hl in reversed(before.splitlines()):
            if hl.strip():
                heading = strip_md(hl)
                break
        add("address", "address", 0.0, addr, addr, label=heading, qual=Qual(context=heading.lower() or None))

    for m in CLOSURE_RE.finditer(md):
        sent = norm_space(m.group(1))
        d = parse_date(m.group(2))
        if not d:
            continue
        add("closure", "date", 0.0, d, sent, label=page.title)
    return out


def _line_at(md: str, pos: int) -> str:
    a = md.rfind("\n", 0, pos) + 1
    b = md.find("\n", pos)
    return strip_md(md[a: b if b >= 0 else len(md)])


def _sentence_at(md: str, pos: int) -> str:
    a = max(md.rfind(". ", 0, pos), md.rfind("\n", 0, pos))
    b_candidates = [x for x in (md.find(". ", pos), md.find("\n", pos)) if x >= 0]
    b = min(b_candidates) if b_candidates else len(md)
    return strip_md(md[a + 1: b + 1])


def extract_page_facts(page: PageRec) -> list[Fact]:
    facts: list[Fact] = []
    for t in parse_tables(page.markdown):
        facts.extend(table_facts(page, t))
    facts.extend(prose_facts(page))
    facts.extend(hours_facts(page))
    facts.extend(misc_facts(page))
    return facts
