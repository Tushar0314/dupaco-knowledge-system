"""Parse a member question into intent plus explicit qualifiers."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from textutil import (
    LONG_DATE_RE,
    MONTH_YEAR_RE,
    MONTHS,
    content_stems,
    iso,
    money_value,
    month_end,
    words_to_digits,
)

# product synonyms as they appear in questions (checked in order)
Q_PRODUCTS: list[tuple[str, str]] = [
    ("construction_loan", r"construction"),
    ("mortgage_relief", r"rate relief"),
    ("achieve_money_market", r"\bachieve\b"),
    ("money_market", r"money[- ]market|\bmma\b|investor'?s choice"),
    ("high_yield_savings", r"high[- ]yield"),
    ("bright_savings", r"\bbright\b"),
    ("launchpad_savings", r"launch ?pad"),
    ("you_name_it_savings", r"you[- ]name[- ]it"),
    ("holiday_club", r"holiday club|christmas club"),
    ("health_savings", r"health savings|\bhsa\b"),
    ("share_savings", r"share savings|regular savings|basic savings|primary savings|savings account"),
    ("first_rate_checking", r"(?:1st|first)[- ]rate"),
    ("free_checking", r"free checking"),
    ("heloc", r"\bheloc\b|home equity line|line of credit on (?:my|your) home"),
    ("home_equity_loan", r"home equity loan"),
    ("home_improvement_loan", r"home improvement"),
    ("powersport_loan", r"\batv\b|snowmobile|jet ?ski|side[- ]by[- ]side|utv"),
    ("boat_rv_loan", r"\bboat\b|\brv\b|camper|motorhome"),
    ("student_loan", r"student loan|student"),
    ("personal_loan", r"personal loan|signature loan|unsecured loan"),
    ("auto_loan", r"\bauto\b|\bcar\b|\bcars\b|vehicle|truck|\bsuv\b|motorcycle"),
    ("mortgage", r"mortgage|home loan|house|\brefi\b|refinanc|purchase loan|\barm\b|adjustable|fixed[- ]rate"),
    ("platinum_visa", r"platinum"),
    ("rewards_visa", r"rewards (?:visa|card|credit)"),
    ("certificate", r"certificate|\bcds?\b|term[- ]share|time deposit|share cert"),
]
FAMILIES = {
    "savings": ["share_savings", "you_name_it_savings", "holiday_club", "bright_savings",
                "launchpad_savings", "high_yield_savings", "money_market", "achieve_money_market",
                "health_savings"],
    "checking": ["first_rate_checking", "free_checking", "checking"],
    "cards": ["platinum_visa", "rewards_visa"],
    "home_equity": ["heloc", "home_equity_loan"],
}
FAMILY_RE = [
    ("cards", r"credit cards?|\bvisa\b|\bcards?\b"),
    ("home_equity", r"home equity"),
    ("checking", r"checking"),
    ("savings", r"savings|saving account"),
]

RATE_WORDS = re.compile(
    r"\brates?\b|\bapys?\b|\baprs?\b|yield|dividend|interest|\bpays?\b|\bearn|%|percent|"
    r"\bhighest\b|\blowest\b|\bbest\b",
    re.I,
)
QUANTITY_RE = re.compile(
    r"\bhow (?:many|much|long|often)\b|\blimit\b|\bfee\b|\bfees\b|\bcost\b|\bprice\b|\bminimum\b|\bmaximum\b|"
    r"\bamount\b|\bnumber\b|\bpercent|\brate\b|\bwhen\b|\bwhat time\b|\bwhat year\b|\bhow old\b",
    re.I,
)
PROCEDURAL_RE = re.compile(
    r"^\s*(?:how (?:do|can|should|would) (?:i|we)|where (?:can|do|should) (?:i|we)|can i\b|is there a way|"
    r"what(?:'s| is) the (?:process|best way|way))",
    re.I,
)
SELF_SERVICE_RE = re.compile(
    r"\b(?:update|change|correct)\b.{0,30}\b(?:my|our)\b.{0,20}\b(?:contact|address|phone|email|e-mail|name|information|info)\b",
    re.I,
)


_NAME_LEAD = {
    "when", "what", "where", "which", "who", "how", "why", "is", "are", "was", "were", "does", "do",
    "did", "will", "can", "could", "the", "a", "an", "your", "my", "our", "dupaco", "dupaco's", "still",
    "open", "close", "closing", "closed", "hours", "lobby", "drive-up", "address", "of", "for", "at",
    "to", "in", "get", "tell", "me", "give", "you", "i", "has", "have", "that", "this", "nearest",
}


@dataclass
class Query:
    raw: str
    text: str
    stems: list[str]
    intent: str = "other"
    product: Optional[str] = None
    family: Optional[str] = None
    metrics: set = field(default_factory=set)
    exclude_metrics: set = field(default_factory=set)
    generic_interest: bool = False
    term_months: Optional[int] = None
    jumbo: Optional[bool] = None
    special: Optional[bool] = None
    segment: Optional[str] = None
    wrapper: Optional[str] = None
    purpose: Optional[str] = None
    home_equity: bool = False
    arm: bool = False
    model_year: Optional[int] = None
    balance: Optional[float] = None
    balance_range: Optional[tuple] = None
    amount: Optional[float] = None
    superlative: Optional[str] = None
    check_value: Optional[float] = None
    as_of_hint: Optional[str] = None
    branch_name: Optional[str] = None
    hours_kind: Optional[str] = None
    list_request: bool = False
    quantity: bool = False
    procedural: bool = False
    self_service: bool = False
    url_target: Optional[str] = None


AS_OF_PATTERNS = [
    re.compile(rf"\b(?:as of|as at|in|on|during|back in|around|by|for|\()\s*({LONG_DATE_RE.pattern})", re.I),
    re.compile(rf"\b(?:as of|as at|in|during|back in|around|for|\()\s*({MONTH_YEAR_RE.pattern})", re.I),
    re.compile(r"\b(?:as of|as at|on)\s+(20\d{2}-\d{2}-\d{2})\b", re.I),
]


def _as_of_hint(raw: str) -> tuple[Optional[str], str]:
    """Date the question itself asks about ("as of May 2026"), and the text with it removed."""
    for rx in AS_OF_PATTERNS:
        m = rx.search(raw)
        if not m:
            continue
        frag = m.group(1)
        d = None
        lm = LONG_DATE_RE.search(frag)
        if lm:
            d = iso(int(lm.group(3)), _mon(lm.group(1)), int(lm.group(2)))
        else:
            ym = MONTH_YEAR_RE.search(frag)
            if ym:
                d = month_end(int(ym.group(2)), _mon(ym.group(1)))
            elif re.fullmatch(r"20\d{2}-\d{2}-\d{2}", frag):
                d = frag
        if d:
            return d, raw[: m.start(1)] + " " + raw[m.end(1):]
    return None, raw


def _mon(name: str) -> int:
    n = name.lower().rstrip(".")
    return MONTHS.get(n) or MONTHS[n[:3]]


AMOUNT_RE = re.compile(
    r"(?:\$\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m|million|thousand)?\b)|(?:\b(\d[\d,]*(?:\.\d{1,2})?)\s*(k|million|thousand|dollars)\b)",
    re.I,
)
TERM_Q_RE = re.compile(r"(?<![\d.])(\d{1,3})\s*[- ]?\s*(months?|mos?\b|mo\.|years?|yrs?\b|yr\b)(?![a-z])", re.I)
MODEL_YEAR_RES = [
    re.compile(r"\bmodel[- ]year\s*((?:19|20)\d{2})\b", re.I),
    re.compile(r"\b((?:19|20)\d{2})\s*(?:model[- ]year|model|vehicle|car|truck|suv|motorcycle|van|auto|[a-z]+\s+(?:car|truck|suv|vehicle))\b", re.I),
]


def _amounts(text: str) -> list[tuple[float, int, int]]:
    out = []
    for m in AMOUNT_RE.finditer(text):
        if m.group(1):
            out.append((money_value(m.group(1), m.group(2)), m.start(), m.end()))
        else:
            suf = m.group(4)
            out.append((money_value(m.group(3), None if suf.lower() == "dollars" else suf), m.start(), m.end()))
    return out


def detect_q_product(t: str) -> Optional[str]:
    for name, rx in Q_PRODUCTS:
        if re.search(rx, t, re.I):
            if name == "student_loan" and not re.search(r"loan|borrow|financ|pay for|tuition|college|university", t):
                continue
            if name == "auto_loan" and re.search(r"auto[- ]?(?:pay|matic|transfer|deposit)", t):
                continue
            return name
    return None


# Metric names as they appear when a member says "not APY" / "not the dividend rate"
_METRIC_EXCLUDE_PATTERNS: list[tuple[str, str]] = [
    ("apy", r"(?:the\s+)?(?:apys?\b|annual percentage yield|\byield\b)"),
    ("dividend_rate", r"(?:the\s+)?(?:dividend(?:\s+rates?)?)"),
    ("apr", r"(?:the\s+)?(?:aprs?\b|annual percentage rate)"),
    ("intro_apr", r"(?:the\s+)?(?:intro(?:ductory)?(?:\s+apr)?)"),
    ("interest_rate", r"(?:the\s+)?(?:interest(?:\s+rates?)?)"),
]
_METRIC_NEGATION = (
    r"(?:not|excluding|except(?:\s+for)?|rather\s+than|instead\s+of|"
    r"as\s+opposed\s+to|other\s+than)\s+"
)


def _apply_metric_exclusions(q: Query, t: str) -> None:
    """Drop metrics the member explicitly ruled out ("dividend rate, not APY")."""
    for metric, pat in _METRIC_EXCLUDE_PATTERNS:
        if re.search(_METRIC_NEGATION + pat, t, re.I):
            q.exclude_metrics.add(metric)
            q.metrics.discard(metric)


def _apply_jumbo_qualifier(q: Query, t: str) -> None:
    """Parse jumbo / non-jumbo before bare ``jumbo`` (which matches inside ``non-jumbo``)."""
    neg = bool(re.search(r"\bnon[- ]?jumbo\b|\bnot\s+jumbo\b", t))
    std = bool(re.search(r"\bstandard\b|\bregular\b", t)) and (
        q.product == "certificate" or bool(re.search(r"certificate|\bcd\b", t))
    )
    # Bare jumbo: word boundary, but not the jumbo inside non-jumbo / non jumbo
    pos = bool(re.search(r"(?<!non-)(?<!non )(?<!not )\bjumbo\b", t))
    if neg and pos and not std:
        # "non-jumbo" alone still has pos=False thanks to lookbehind; if both true, ambiguous
        q.jumbo = None
    elif neg:
        q.jumbo = False
    elif pos and std:
        # "jumbo or standard" / "jumbo vs regular" — ask rather than pick a tier
        q.jumbo = None
    elif pos:
        q.jumbo = True
    elif std:
        q.jumbo = False


def parse_question(question: str) -> Query:
    raw = question or ""
    hint, stripped = _as_of_hint(raw)
    t = words_to_digits(stripped.lower())
    t = t.replace("’", "'")
    q = Query(raw=raw, text=t, stems=content_stems(stripped), as_of_hint=hint)

    q.quantity = bool(QUANTITY_RE.search(t))
    q.procedural = bool(PROCEDURAL_RE.search(t))
    q.self_service = bool(SELF_SERVICE_RE.search(t))
    q.list_request = bool(re.search(r"\b(?:what|which) (?:\w+ ){0,3}(?:do you|does dupaco) (?:offer|have)|\blist\b|\ball\b|\bevery\b|\beach\b|\btypes of\b|\boptions\b", t))

    # ---- metrics (positive mentions, then exclusions like "not APY")
    if re.search(r"\bapys?\b|annual percentage yield|\byield\b", t):
        q.metrics.add("apy")
    if re.search(r"dividend", t):
        q.metrics.add("dividend_rate")
    if re.search(r"\baprs?\b|annual percentage rate", t):
        q.metrics.add("apr")
    if re.search(r"\bintro(?:ductory)?\b|balance[- ]transfer", t):
        q.metrics.add("intro_apr")
    q.generic_interest = bool(re.search(r"interest rate|\binterest\b", t))
    _apply_metric_exclusions(q, t)

    # ---- product / family
    q.product = detect_q_product(t)
    if q.product is None:
        for fam, rx in FAMILY_RE:
            if re.search(rx, t):
                q.family = fam
                break
    if q.product in ("platinum_visa", "rewards_visa"):
        q.family = "cards"
    if q.product in ("heloc", "home_equity_loan"):
        q.family = "home_equity"
    if q.product == "share_savings" and not re.search(r"share savings|regular savings|basic savings|primary savings", t):
        q.product, q.family = None, "savings"

    # ---- qualifiers
    q.segment = "business" if re.search(r"\bbusiness\b|\bcommercial\b", t) else None
    if re.search(r"\broth\b", t):
        q.wrapper = "roth"
    elif re.search(r"traditional ira", t):
        q.wrapper = "traditional"
    elif re.search(r"\biras?\b|retirement", t):
        q.wrapper = "ira"
    if q.wrapper and q.product is None and q.family is None:
        q.product = "certificate" if re.search(r"\d+\s*-?\s*month|certificate|\bcd\b|special", t) else "ira_savings"

    # Negative jumbo qualifiers before positive "jumbo" (which also matches inside "non-jumbo")
    _apply_jumbo_qualifier(q, t)
    if re.search(r"\bspecial\b|promo", t) and q.product == "certificate":
        q.special = True

    is_mortgage = q.product in ("mortgage", "mortgage_relief")
    if is_mortgage or q.family == "home_equity":
        if re.search(r"refinanc|\brefi\b", t):
            q.purpose = "refinance"
        elif re.search(r"purchas|\bbuy|buying|new home", t):
            q.purpose = "purchase"
    q.home_equity = bool(re.search(r"home equity", t))
    q.arm = bool(re.search(r"\barm\b|adjustable|\b\d+\s*/\s*\d+\b", t)) and is_mortgage

    for rx in MODEL_YEAR_RES:
        m = rx.search(t)
        if m:
            q.model_year = int(m.group(1))
            break
    if q.model_year is None and q.product == "auto_loan":
        m = re.search(r"\b((?:19|20)\d{2})\b", t)
        if m:
            q.model_year = int(m.group(1))

    tm = None
    for m in TERM_Q_RE.finditer(t):
        n = int(m.group(1))
        unit = m.group(2).lower()
        if unit.startswith("y") and re.match(r"\s*old", t[m.end():]):
            continue
        tm = n * 12 if unit.startswith("y") else n
        break
    q.term_months = tm

    amts = _amounts(t)
    deposit = q.product in FAMILIES["savings"] + FAMILIES["checking"] + ["certificate", "ira_savings"] \
        or q.family in ("savings", "checking")
    if amts:
        m = re.search(r"between\s+\$?\s*([\d,]+(?:\.\d+)?)\s*(k)?\s*(?:and|to|-)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(k)?", t)
        if m and deposit:
            q.balance_range = (money_value(m.group(1), m.group(2)), money_value(m.group(3), m.group(4)))
        elif deposit:
            val = amts[0][0]
            ctx = t[max(0, amts[0][1] - 25): amts[0][1]]
            if re.search(r"over|more than|above|at least", ctx):
                q.balance_range = (val + 0.01 if "over" in ctx or "more than" in ctx or "above" in ctx else val, None)
            elif re.search(r"under|less than|below", ctx):
                q.balance_range = (0.0, val - 0.01)
            else:
                q.balance = val
        else:
            q.amount = amts[0][0]
    if deposit and q.balance is None and q.balance_range is None:
        if re.search(r"\b(?:zero|no|empty)\s+balance\b|\$0\b|balance of 0\b", t):
            q.balance = 0.0

    if re.search(r"\bhighest\b|\bbest\b|\btop\b|\bmaximum\b|\bmost\b", t):
        q.superlative = "highest"
    elif re.search(r"\blowest\b|\bcheapest\b|\bminimum rate\b|\bleast\b", t):
        q.superlative = "lowest"
    pm = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", t)
    if pm:
        q.check_value = float(pm.group(1))

    # ---- branch names
    bm = re.search(r"(?:the\s+)?([a-z0-9][\w.'-]*(?:\s+[\w.'-]+){0,3}?)\s+(?:branch|location|office)\b(?!es)", t)
    if bm:
        name = re.sub(r"^(?:the|a|an|your|my|our|dupaco|dupaco's|nearest|closest|local|each|every|any|all|which|what|same)\s+", "", bm.group(1).strip())
        name = re.sub(r"^(?:for|of|at|is|about|from|to)\s+(?:the\s+)?", "", name)
        if name and not re.fullmatch(r"(?:the|a|an|your|my|our|dupaco|nearest|closest|local|each|every|any|all|which|what|same|full[- ]service|new|main|one|this|that|hours(?: for)?|lobby hours(?: for)?|address(?: of)?)", name):
            name = re.sub(r"^.*\b(?:for|of|at|about)\s+(?:the\s+)?", "", name)
            # keep only the trailing run of name words ("when does the hy-vee" -> "hy-vee")
            words = name.split()
            while words and words[0] in _NAME_LEAD:
                words.pop(0)
            for i in range(len(words) - 1, -1, -1):
                if words[i] in _NAME_LEAD:
                    words = words[i + 1:]
                    break
            q.branch_name = " ".join(words) or None

    q.intent = _intent(q, t)
    return q


def _intent(q: Query, t: str) -> str:
    if re.search(r"\blinks?\b|\burl\b|web ?site|web address|web page|webpage", t):
        if re.search(r"\bjoin|become a member|membership", t):
            q.url_target = "join"
        elif re.search(r"locator|find (?:a|the|your) (?:branch|atm|location)|branch(?:es)? and atm|atm", t):
            q.url_target = "locator"
        elif q.product or q.family or RATE_WORDS.search(t):
            q.url_target = "rates"
        if q.url_target:
            return "url"
    if re.search(r"\bjoin\b", t) and re.search(r"online|\bhow\b|where", t) and not RATE_WORDS.search(t):
        q.url_target = "join"
        return "url"
    if re.search(r"routing|\baba\b|transit number", t):
        return "routing"
    if re.search(r"how many", t) and re.search(r"branch|location|office", t):
        return "branch_count"
    if re.search(r"drive[- ]?(?:up|thru|through)", t) and re.search(r"hour|open|close|time|when", t):
        q.hours_kind = "drive_up"
        return "hours"
    if re.search(r"\bhours?\b|what time|open on (?:saturday|sunday)|opening time|closing time", t):
        q.hours_kind = "lobby"
        return "hours"
    if q.branch_name and re.search(r"\bclos(?:e|es|ed|ing|ure)\b|still open|shut", t):
        return "closure"
    if q.branch_name and re.search(r"address|where is|located|location of|find the", t):
        return "address"
    if re.search(r"eligib|who can (?:join|become)|become a member|qualif\w* (?:for|to) (?:join|membership)|membership requirement|can i join", t):
        return "membership"
    if re.search(r"\bfees?\b|\bcharge for\b|\bcost to\b", t) and not re.search(r"\brate\b|\baprs?\b|\bapys?\b", t):
        return "fee"
    if (q.product or q.family or q.wrapper) and RATE_WORDS.search(t):
        return "rate"
    if q.product == "construction_loan":
        return "rate" if RATE_WORDS.search(t) else "other"
    if RATE_WORDS.search(t) and re.search(r"\b(?:loan|account|deposit|certificate)s?\b", t) and re.search(r"\brates?\b|\bapys?\b|\baprs?\b", t):
        return "rate"
    if q.self_service:
        return "self_service"
    return "other"
