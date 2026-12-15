"""Lightweight intent + qualifier parsing for member questions."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Query:
    raw: str
    text: str
    intent: str
    months: str | None = None
    years: str | None = None
    jumbo: bool = False
    model_year: str | None = None
    balance: float | None = None
    product_hint: str | None = None
    branch_name: str | None = None
    wants_list: bool = False
    refuse: str | None = None  # arm / construction / mullan


MONTH_RE = re.compile(r"(\d+)\s*[- ]?\s*month", re.I)
YEAR_RE = re.compile(r"(\d+)\s*[- ]?\s*year", re.I)
WORD_MONTHS = {
    "six": "6",
    "ten": "10",
    "twelve": "12",
    "seventeen": "17",
    "eighteen": "18",
    "twenty-four": "24",
    "twenty four": "24",
    "thirty": "30",
    "thirty-six": "36",
    "thirty six": "36",
    "forty-eight": "48",
    "forty eight": "48",
    "sixty": "60",
    "seventy-two": "72",
    "seventy two": "72",
    "eighty-four": "84",
    "eighty four": "84",
}
WORD_MONTH_RE = re.compile(
    r"\b(eighty-four|eighty four|seventy-two|seventy two|forty-eight|forty eight|"
    r"thirty-six|thirty six|twenty-four|twenty four|seventeen|eighteen|"
    r"twelve|thirty|sixty|six|ten)\s*[- ]?month",
    re.I,
)
ARM_RE = re.compile(r"\b(\d)\s*/\s*(\d)\b")
MONEY_RE = re.compile(r"\$\s*([\d,]+(?:\.\d+)?)")
BETWEEN_RE = re.compile(
    r"between\s+\$?\s*([\d,]+)\s+and\s+\$?\s*([\d,]+)",
    re.I,
)
MY_RE = re.compile(r"\b(20\d{2})\b")


def parse_question(question: str) -> Query:
    raw = question or ""
    q = raw.lower()
    qn = re.sub(r"[^a-z0-9$%./ -]+", " ", q)
    qn = re.sub(r"[-–—]", " ", qn)
    qn = re.sub(r"\s+", " ", qn).strip()

    months = None
    m = MONTH_RE.search(q)
    if m:
        months = m.group(1)
    else:
        wm = WORD_MONTH_RE.search(q)
        if wm:
            months = WORD_MONTHS.get(wm.group(1).lower().replace("  ", " "))
    years = None
    m = YEAR_RE.search(q)
    if m:
        years = m.group(1)
    jumbo = "jumbo" in qn
    model_year = None
    for ym in MY_RE.findall(q):
        y = int(ym)
        if 2015 <= y <= 2030:
            model_year = ym
            break
    balance = None
    bm = BETWEEN_RE.search(raw)
    if bm:
        balance = float(bm.group(1).replace(",", ""))
    else:
        mm = MONEY_RE.search(raw)
        if mm and "15,000" not in raw:  # don't treat Home$tart amount as a balance query
            try:
                balance = float(mm.group(1).replace(",", ""))
            except ValueError:
                pass

    branch_name = None
    if "galena" in qn:
        branch_name = "galena"
    elif "mullan" in qn:
        branch_name = "mullan"
    elif "hy-vee" in q or "hy vee" in qn or "hyvee" in qn:
        branch_name = "hyvee"

    refuse = None
    if ARM_RE.search(q) or "adjustable-rate" in qn or "arm" in qn.split():
        if "7/1" in q or "7 / 1" in q or re.search(r"\b7/1\b", q):
            refuse = "arm"
    if "construction" in qn and ("rate" in qn or "interest" in qn or "apr" in qn or "charge" in qn):
        refuse = "construction"
    if branch_name == "mullan" and ("hour" in qn or "address" in qn or "lobby" in qn):
        refuse = "mullan"

    intent = "unknown"
    wants_list = False

    if refuse:
        intent = "refuse"
    elif "lost" in qn and ("debit" in qn or "card" in qn):
        intent = "fee_lost_debit"
    elif "routing" in qn:
        intent = "routing"
    elif "home$tart" in q or "homestart" in qn or "home start" in qn:
        intent = "homestart"
    elif "forbes" in qn:
        intent = "forbes"
    elif "volunteer time" in qn or "vto" in qn.split():
        intent = "vto"
    elif "apple pay" in qn or "google pay" in qn or "samsung pay" in qn or "mobile wallet" in qn:
        intent = "mobile_wallet"
    elif "student" in qn and ("loan" in qn or "university" in qn or "flex" in qn):
        intent = "student_loan"
    elif "join" in qn and ("online" in qn or "url" in qn or "how do i" in qn or "how can i" in qn):
        intent = "join_url"
    elif ("eligible" in qn or "eligibility" in qn or "who can" in qn or "become a" in qn) and (
        "member" in qn or "join" in qn
    ):
        intent = "membership"
    elif "locator" in qn or (("branch" in qn or "atm" in qn) and ("url" in qn or "link" in qn or "website" in qn)):
        intent = "locator_url"
    elif ("certificate" in qn or " cd " in f" {qn} " or qn.endswith(" cd") or "cd /" in qn or "cd/" in qn) and (
        "link" in qn or "url" in qn or "website" in qn
    ):
        intent = "cd_rates_url"
    elif "hy-vee" in q or "hy vee" in qn or "hyvee" in qn:
        if "close" in qn or "open" in qn or "still" in qn:
            intent = "hyvee_close"
        elif "where" in qn or "go" in qn or "full-service" in qn or "full service" in qn:
            intent = "hyvee_redirect"
        else:
            intent = "hyvee_close"
    elif "how many" in qn and "branch" in qn:
        intent = "branch_count"
    elif branch_name == "galena" and ("address" in qn or "where" in qn):
        intent = "branch_address"
    elif "drive-up" in qn or "drive up" in qn:
        intent = "hours_driveup"
    elif "lobby hour" in qn or "hours" in qn and "branch" in qn:
        if "same" in qn or "all" in qn and "same" in qn:
            intent = "hours_vary"
        elif branch_name:
            intent = "hours_named"
        else:
            intent = "hours_lobby"
    elif "lobby hours" in qn or (qn.startswith("what are") and "hours" in qn):
        if "same" in qn:
            intent = "hours_vary"
        else:
            intent = "hours_lobby"
    elif "contact information" in qn or "update my contact" in qn:
        intent = "contact_update"
    elif "bright savings" in qn:
        intent = "bright_savings"
    elif "share savings" in qn or ("savings" in qn and ("tier" in qn or "highest" in qn or "0.35" in qn)):
        intent = "share_savings"
    elif "checking" in qn and ("rate" in qn or "apy" in qn or "interest" in qn):
        intent = "checking"
    elif "credit card" in qn or "visa" in qn:
        intent = "credit_cards"
        if "platinum" in qn and "business" not in qn:
            intent = "platinum_visa"
            product_hint = "platinum"
        else:
            wants_list = True
    elif "mortgage" in qn or "home loan" in qn:
        intent = "mortgage"
    elif "auto" in qn or "vehicle" in qn or "car loan" in qn:
        intent = "auto"
    elif "personal loan" in qn:
        intent = "personal_loan"
    elif "certificate" in qn or "share certificate" in qn or re.search(r"\bcd\b", qn) or "certificate of account" in qn:
        intent = "certificate"
        wants_list = not bool(months)
    elif "student loan" in qn:
        intent = "student_loan"

    product_hint = None
    if "platinum" in qn:
        product_hint = "platinum"

    return Query(
        raw=raw,
        text=qn,
        intent=intent,
        months=months,
        years=years,
        jumbo=jumbo,
        model_year=model_year,
        balance=balance,
        product_hint=product_hint,
        branch_name=branch_name,
        wants_list=wants_list,
        refuse=refuse,
    )
