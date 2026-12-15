"""Data types: contract-compatible Answer/Source/Conflict plus internal Fact."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

try:  # the harness puts its folder on sys.path; reuse its classes when present
    from contract import Answer, Conflict, Source  # type: ignore
except Exception:  # pragma: no cover - exercised when run outside the harness

    @dataclass
    class Source:  # type: ignore[no-redef]
        url: str
        snapshot_id: Optional[str] = None
        quote: Optional[str] = None

    @dataclass
    class Answer:  # type: ignore[no-redef]
        text: str
        sources: list = field(default_factory=list)
        confident: bool = True
        conflict_note: Optional[str] = None

    @dataclass
    class Conflict:  # type: ignore[no-redef]
        topic: str
        values: list
        sources: list
        resolution: Optional[str] = None
        reason: Optional[str] = None


@dataclass(frozen=True)
class Qual:
    """Qualifiers that make two numbers different facts rather than a conflict.

    Ranges are inclusive and stored in the unit of the qualifier (dollars,
    model years). ``None`` on one side of a range means open-ended.
    """

    segment: str = "personal"          # personal | business
    wrapper: Optional[str] = None      # None | roth | traditional (IRA certificates)
    term_months: Optional[int] = None
    jumbo: bool = False
    special: bool = False
    purpose: Optional[str] = None      # purchase | refinance (mortgages)
    context: Optional[str] = None      # e.g. "home equity refinance", "intro 6 months"
    year_lo: Optional[int] = None
    year_hi: Optional[int] = None
    bal_lo: Optional[float] = None
    bal_hi: Optional[float] = None
    amt_lo: Optional[float] = None
    amt_hi: Optional[float] = None

    @property
    def has_years(self) -> bool:
        return self.year_lo is not None or self.year_hi is not None

    @property
    def has_balance(self) -> bool:
        return self.bal_lo is not None or self.bal_hi is not None

    @property
    def has_amount(self) -> bool:
        return self.amt_lo is not None or self.amt_hi is not None

    def without_years(self) -> "Qual":
        return replace(self, year_lo=None, year_hi=None)


@dataclass(frozen=True)
class Fact:
    product: str          # e.g. certificate, share_savings, auto_loan, mortgage
    metric: str           # apy | dividend_rate | interest_rate | apr | intro_apr | fee | ...
    qual: Qual
    value: float          # numeric value (percent points, dollars, count)
    display: str          # value as printed on the page, e.g. "4.20%" or "12.50% – 19.50%"
    label: str            # row label / item name as printed
    quote: str            # verbatim line from the page that states the value
    url: str
    snapshot_id: str
    taken_on: str
    fetched_at: str
    authority: int
    page_kind: str
    value_hi: Optional[float] = None
    detail: str = ""                  # descriptive cells of the row, verbatim (product, tier, term)
    effective: Optional[str] = None   # ISO date the page says the value took effect
    expires: Optional[str] = None     # ISO date after which the value is no longer offered
    min_earn: Optional[float] = None

    @property
    def identity(self) -> tuple:
        return (self.product, self.metric, self.qual)

    def valid_on(self, day: str) -> bool:
        if self.effective and self.effective > day:
            return False
        if self.expires and self.expires < day:
            return False
        return True


@dataclass(frozen=True)
class PageRec:
    url: str
    title: str
    markdown: str
    snapshot_id: str
    taken_on: str
    fetched_at: str
    authority: int
    kind: str
    published: Optional[str]  # publication date printed on the page (press releases, blogs)


def to_source(url: str, snapshot_id: str, quote: str) -> Source:
    return Source(url=url, snapshot_id=snapshot_id, quote=quote)
