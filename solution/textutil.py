"""Small text helpers shared by extraction, question parsing and retrieval."""
from __future__ import annotations

import calendar
import re

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
MONTH_NAMES_RE = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)

PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
MONEY_RE = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m|million|thousand)?\b", re.I)
BARE_MONEY_RE = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*(k|m|million|thousand|dollars)\b", re.I)

ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
US_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b")
LONG_DATE_RE = re.compile(rf"\b({MONTH_NAMES_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d{{2}})\b", re.I)
MONTH_YEAR_RE = re.compile(rf"\b({MONTH_NAMES_RE})\.?,?\s+(20\d{{2}})\b", re.I)

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_NUMWORD_RE = re.compile(
    r"\b(?:(" + "|".join(_TENS) + r")(?:[\s-]+(" + "|".join(k for k in _UNITS if _UNITS[k] < 10 and k != "zero") + r"))?"
    r"|(" + "|".join(_UNITS) + r"))\b",
    re.I,
)


def words_to_digits(text: str) -> str:
    """'seventeen-month' -> '17-month', 'thirty year' -> '30 year'."""

    def rep(m: re.Match) -> str:
        if m.group(1):
            return str(_TENS[m.group(1).lower()] + (_UNITS[m.group(2).lower()] if m.group(2) else 0))
        return str(_UNITS[m.group(3).lower()])

    return _NUMWORD_RE.sub(rep, text)


def parse_pct(text: str) -> tuple[float, str] | None:
    m = PCT_RE.search(text or "")
    if not m:
        return None
    return float(m.group(1)), m.group(1) + "%"


def money_value(num: str, suffix: str | None = None) -> float:
    v = float(num.replace(",", ""))
    s = (suffix or "").lower()
    if s in ("k", "thousand"):
        v *= 1_000
    elif s in ("m", "million"):
        v *= 1_000_000
    return v


def parse_money_all(text: str) -> list[float]:
    out = [money_value(m.group(1), m.group(2)) for m in MONEY_RE.finditer(text or "")]
    if not out:
        out = [money_value(m.group(1), m.group(2) if m.group(2).lower() != "dollars" else None)
               for m in BARE_MONEY_RE.finditer(text or "")]
    return out


def iso(y: int, m: int, d: int) -> str | None:
    try:
        last = calendar.monthrange(y, m)[1]
    except (ValueError, calendar.IllegalMonthError):
        return None
    if not 1 <= d <= last:
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def month_end(y: int, m: int) -> str:
    return iso(y, m, calendar.monthrange(y, m)[1]) or f"{y:04d}-{m:02d}-28"


def parse_date(text: str) -> str | None:
    """First explicit calendar date in text -> ISO, else None."""
    found = all_dates(text or "")
    return found[0][1] if found else None


def _month_key(name: str) -> int:
    n = name.lower().rstrip(".")
    if n in MONTHS:
        return MONTHS[n]
    return MONTHS[n[:3]]


def all_dates(text: str) -> list[tuple[int, str, str]]:
    """(position, iso_date, matched_text) for every explicit date."""
    out = []
    for m in ISO_DATE_RE.finditer(text):
        d = iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            out.append((m.start(), d, m.group(0)))
    for m in US_DATE_RE.finditer(text):
        d = iso(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        if d:
            out.append((m.start(), d, m.group(0)))
    for m in LONG_DATE_RE.finditer(text):
        d = iso(int(m.group(3)), _month_key(m.group(1)), int(m.group(2)))
        if d:
            out.append((m.start(), d, m.group(0)))
    out.sort()
    return out


STOPWORDS = set(
    """a an the and or of to in on for at by with from as is are was were be been being am do does did
    doing have has had having i me my mine we our ours you your yours he she it its they them their
    this that these those what which who whom whose when where why how can could would should will
    shall may might must if then than so not no yes any some all each every there here about into
    over under up down out off again further once also just only very too more most much many such
    own same other both few nor s t don now get got give tell please know let need want like make
    dupaco dupaco's credit union cu currently current right today offer offers provide find see
    use using via per one ok okay hi hello thanks thank us info information""".split()
)


_SUFFIXES = ("ations", "ation", "itions", "ition", "ements", "ement", "ments", "ment", "ings", "ing",
             "ures", "ure", "ities", "ity", "ness", "ied", "ies", "ed", "es", "ly", "s", "e")


def stem(tok: str) -> str:
    t = tok.lower().strip("'’")
    if t.endswith("'s") or t.endswith("’s"):
        t = t[:-2]
    if t.isdigit() or "$" in t:
        return t[:8]
    if not t.endswith("ss"):
        for suf in _SUFFIXES:
            if t.endswith(suf) and len(t) - len(suf) >= 3:
                t = t[: -len(suf)]
                break
    return t[:6]


TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9$'’.]*[a-z0-9]|[a-z0-9]", re.I)


def tokens(text: str) -> list[str]:
    out = []
    for raw in TOKEN_RE.findall((text or "").lower()):
        raw = raw.rstrip(".")
        for part in re.split(r"[.]", raw) if not re.match(r"^\d", raw) else [raw]:
            if part:
                out.append(part)
    return out


def content_stems(text: str) -> list[str]:
    seen, out = set(), []
    for t in tokens(text):
        if t in STOPWORDS or len(t) < 2:
            continue
        s = stem(t)
        if s in STOPWORDS or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def strip_md(s: str) -> str:
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s or "")
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"^#+\s*", "", s.strip())
    s = re.sub(r"\\([\\*_\[\]()#|-])", r"\1", s)
    return norm_space(s)
