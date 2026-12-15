"""Extract structured facts from snapshot markdown pages."""
from __future__ import annotations

import re
from urllib.parse import urlparse

from models import Fact

SEP_RE = re.compile(r"\s*\|\s*")
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
MONEY_RE = re.compile(r"\$\s*([\d,]+(?:\.\d+)?)")
MONTH_TERM_RE = re.compile(r"(\d+)\s*[- ]?\s*month", re.I)
YEAR_TERM_RE = re.compile(r"(\d+)\s*[- ]?\s*year", re.I)
ENDED_RE = re.compile(r"(?:offer\s+)?ended\s+(\d{4}-\d{2}-\d{2})", re.I)
EFFECTIVE_RE = re.compile(r"effective\s+as\s+of\s+(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})", re.I)
PROSE_CD_RE = re.compile(
    r"(\d+)\s*[- ]?\s*month\s+(?:fixed\s+)?(?:jumbo\s+)?(?:certificate|cd|share certificate)[^\n%]{0,80}?APY[:\s]+(\d+(?:\.\d+)?)\s*%",
    re.I,
)
PROSE_CD_RE2 = re.compile(
    r"(\d+)\s*[- ]?\s*month\s+certificate\s+APY:\s*(\d+(?:\.\d+)?)\s*%",
    re.I,
)
FEE_RE = re.compile(
    r"lost\s+debit\s+card[^\n$]{0,80}\$\s*(\d+(?:\.\d+)?)",
    re.I,
)
BRANCH_COUNT_RE = re.compile(r"(\d+)\s+branch\s+office\s+locations", re.I)
BRANCH_COUNT_RE2 = re.compile(r"operates\s+(\d+)\s+branches", re.I)
ROUTING_RE = re.compile(r"\b(273974581)\b")
PHONE_RE = re.compile(r"\b(800[-.]?373[-.]?7600)\b")
HOMESTART_RE = re.compile(r"Home\$tart.{0,200}?\$\s*(15,000|15000)", re.I | re.S)
FORBES_FIFTH_RE = re.compile(r"fifth time Forbes recognized|Forbes.{0,80}fifth time", re.I | re.S)
HYVEE_RE = re.compile(r"Hy-Vee[^\n]{0,80}close[^\n]{0,40}(March 31, 2026)", re.I)
HYVEE_RE2 = re.compile(r"(March 31, 2026)[^\n]{0,80}Hy-Vee", re.I)
VTO_RE = re.compile(r"(294)\s+Dupaco employees", re.I)
APPLE_RE = re.compile(r"Apple Pay", re.I)
GOOGLE_RE = re.compile(r"Google Pay", re.I)
SAMSUNG_RE = re.compile(r"Samsung Pay", re.I)
GALENA_RE = re.compile(
    r"(11375\s+Oldenburg(?:\s+(?:Ln|Lane|Ln\.))?[^\n]{0,40}61036)",
    re.I,
)
IOWA_RE = re.compile(r"\bIowa\b")
ILLINOIS_RE = re.compile(r"\bIllinois\b")
WISCONSIN_RE = re.compile(r"\bWisconsin\b")
LIVE_WORK_RE = re.compile(r"live or work", re.I)
STUDENT_FLEX_RE = re.compile(r"flexible repayment|student loan", re.I)
ORIGINATION_RE = re.compile(r"\$0 origination|no origination", re.I)
KEYWEST_RE = re.compile(r"Key West", re.I)
SYCAMORE_RE = re.compile(r"Sycamore", re.I)
HOURS_BLOCK_RE = re.compile(
    r"(Monday[-–]Thursday:\s*8:30\s*a\.?m\.?\s*[-–]\s*5\s*p\.?m\.?."
    r"{0,120}Saturday:\s*8:30\s*a\.?m\.?\s*[-–]\s*12:30\s*p\.?m\.?)",
    re.I | re.S,
)
DRIVEUP_RE = re.compile(
    r"Drive-up.{0,40}Monday[-–]Friday:\s*8\s*a\.?m\.?\s*[-–]\s*6\s*p\.?m\.?",
    re.I | re.S,
)
NINE_FIVE_RE = re.compile(r"Monday[-–]Friday:\s*9\s*a\.?m\.?\s*[-–]\s*5\s*p\.?m\.?", re.I)
NOON_SAT_RE = re.compile(r"Saturday:\s*9\s*a\.?m\.?\s*[-–]\s*noon", re.I)


def normalize_url(url: str) -> str:
    p = urlparse(url if "://" in url else "https://" + url)
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.rstrip("/").lower()
    return host + path


def page_authority(url: str, title: str = "") -> int:
    u = (url or "").lower()
    t = (title or "").lower()
    if re.search(r"/20(18|19|20|21|22|23|24)/", u):
        return 1
    if "/learn/blog" in u or "/learn/blog/" in u:
        return 1
    if "/hubfs/" in u or u.endswith(".pdf"):
        return 2
    if "/newsroom/" in u:
        return 5
    if any(
        s in u
        for s in (
            "/personal/savings-account",
            "/personal/loans/auto",
            "/personal/loans/home-loans",
            "/personal/loans/personal-loans",
            "/personal/credit-cards",
            "/personal/checking",
            "/personal/loans/student",
            "/business/credit-cards",
            "/business/rates",
            "/business/checking",
            "/checking",
            "/rates",
            "/contact",
            "/about/join",
        )
    ):
        return 9
    if "/personal/" in u or "/business/" in u or "/about/" in u:
        return 7
    if "/connect/" in u or "mobile-banking" in u or "mobile-payments" in u:
        return 7
    if "/business/cash-management" in u:
        return 9
    path = urlparse(u if "://" in u else "https://" + u).path.rstrip("/")
    if path in ("", "/"):
        return 8
    if "rate" in t:
        return 6
    return 3


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def parse_tables(md: str) -> list[tuple[list[str], list[list[str]]]]:
    tables = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if (
            line.strip().startswith("|")
            and i + 1 < len(lines)
            and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1])
        ):
            header = _cells(line)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                row = _cells(lines[i])
                if row and not all(re.fullmatch(r":?-{3,}:?", c) for c in row):
                    rows.append(row)
                i += 1
            tables.append((header, rows))
        else:
            i += 1
    return tables


def _hdr(header: list[str]) -> str:
    return " | ".join(h.lower() for h in header)


def _pct(text: str) -> str | None:
    m = PCT_RE.search(text or "")
    return f"{m.group(1)}%" if m else None


def _clean_pct(text: str) -> str | None:
    m = PCT_RE.search(text or "")
    if not m:
        return None
    return f"{float(m.group(1)):.2f}%".replace(".00%", ".00%").rstrip("0").rstrip(".") + (
        "%" if "." in f"{float(m.group(1)):.4f}" else "%"
    )


def norm_pct(text: str) -> str | None:
    m = PCT_RE.search(text or "")
    if not m:
        return None
    val = float(m.group(1))
    if val == int(val) and "." not in m.group(1):
        return f"{int(val)}%"
    s = f"{val:.4f}".rstrip("0").rstrip(".")
    return s + "%"


def _is_jumbo(text: str) -> bool:
    return "jumbo" in (text or "").lower()


def _term_months(text: str) -> str | None:
    m = MONTH_TERM_RE.search(text or "")
    if m:
        return m.group(1)
    return None


def _term_years(text: str) -> str | None:
    m = YEAR_TERM_RE.search(text or "")
    if m:
        return m.group(1)
    return None


def _money_tier(text: str) -> str:
    t = (text or "").lower().replace(",", "")
    nums = [n.replace(",", "") for n in re.findall(r"\$?\s*([\d]+(?:\.\d+)?)", text or "")]
    if "25,000+" in text or "25000+" in t or "$25,000+" in text:
        return "25000+"
    if "10,000" in text and "24,999" in text:
        return "10000-24999"
    if "5,000" in text and "24,999" in text:
        return "5000-24999"
    if "2,500" in text and "9,999" in text:
        return "2500-9999"
    if re.search(r"\$100\s*[–-]", text) and "2,499" in text:
        return "100-2499"
    if "25,000" in text and ("99,999" in text or "and up" in t or "+" in text):
        if "100,000+" in text or "100000+" in t:
            return "100000+"
        if "24,999" in text:
            return "10000-24999"
        return "25000+"
    if nums:
        return nums[0]
    return re.sub(r"\s+", " ", (text or "").lower())[:40]


def extract_page_facts(
    url: str,
    title: str,
    markdown: str,
    snapshot_id: str,
    taken_on: str,
    fetched_at: str = "",
) -> list[Fact]:
    auth = page_authority(url, title)
    facts: list[Fact] = []
    md = markdown or ""
    heading = ""

    def add(key, product, metric, value, display, quote="", authority=None):
        if not value:
            return
        facts.append(
            Fact(
                key=key,
                product=product,
                metric=metric,
                value=value,
                display=display,
                url=url,
                snapshot_id=snapshot_id,
                taken_on=taken_on,
                authority=authority if authority is not None else auth,
                quote=(quote or display)[:240],
                fetched_at=fetched_at,
            )
        )

    # Expired promo: still extract but mark low authority if ended before taken_on
    ended = ENDED_RE.search(md)
    expired = False
    if ended and ended.group(1) < taken_on:
        expired = True

    tables = parse_tables(md)
    # Walk lines to attach nearby headings to tables
    lines = md.splitlines()
    last_heading = ""
    table_idx = 0
    i = 0
    table_heads: list[str] = []
    while i < len(lines):
        if lines[i].startswith("#"):
            last_heading = re.sub(r"^#+\s*", "", lines[i]).strip()
        if (
            lines[i].strip().startswith("|")
            and i + 1 < len(lines)
            and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1])
        ):
            table_heads.append(last_heading)
            while i < len(lines) and lines[i].strip().startswith("|"):
                i += 1
            continue
        # non-heading caption lines immediately above tables
        if lines[i].strip() and not lines[i].startswith("|") and not lines[i].startswith("#"):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            nxt2 = lines[i + 2] if i + 2 < len(lines) else ""
            if nxt.strip().startswith("|") and re.match(r"^\s*\|[\s:|-]+\|\s*$", nxt2):
                last_heading = lines[i].strip()
        i += 1

    # Re-parse with captions: use table order
    # Simpler: for each table, use header names
    for ti, (header, rows) in enumerate(tables):
        h = _hdr(header)
        caption = table_heads[ti] if ti < len(table_heads) else ""
        cap = (caption + " " + h).lower()

        row0 = " ".join(rows[0]).lower() if rows else ""
        # Certificates (do not use "min. to earn" alone — savings tables share that column)
        is_cd_table = (
            "certificate" in h
            or "certificate" in cap
            or "certificate" in row0
            or "term share" in cap
            or ("term" in h and "apy" in h and "month" in row0 and "balance" not in h)
        )
        if is_cd_table:
            name_i = 0
            apy_i = None
            rate_i = None
            min_i = None
            for j, col in enumerate(header):
                cl = col.lower()
                if "apy" in cl or "yield" in cl:
                    apy_i = j
                elif "dividend" in cl or (cl.strip() == "rate"):
                    rate_i = j
                elif "min" in cl:
                    min_i = j
                elif "certificate" in cl or "account type" in cl:
                    name_i = j
            for row in rows:
                name = row[name_i] if name_i < len(row) else (row[0] if row else "")
                if not name or name.lower().startswith("---"):
                    continue
                if "apy" not in h and "yield" not in h:
                    # might be a different table
                    pass
                apy = norm_pct(row[apy_i]) if apy_i is not None and apy_i < len(row) else None
                rate = norm_pct(row[rate_i]) if rate_i is not None and rate_i < len(row) else None
                jumbo = "jumbo" if _is_jumbo(name) else "standard"
                months = _term_months(name)
                if months and apy:
                    a = 0 if expired else auth
                    add(
                        f"cd|{months}|{jumbo}|apy",
                        "certificate",
                        "apy",
                        apy,
                        f"{name}: {apy} APY",
                        name + " " + apy,
                        authority=a,
                    )
                if months and rate:
                    add(
                        f"cd|{months}|{jumbo}|rate",
                        "certificate",
                        "rate",
                        rate,
                        f"{name}: {rate} dividend rate",
                        authority=0 if expired else auth,
                    )
            continue

        # Savings / checking with balance tiers
        if "balance" in h and ("apy" in h or "yield" in h or "dividend" in h):
            name_i = 0
            tier_i = None
            apy_i = None
            rate_i = None
            for j, col in enumerate(header):
                cl = col.lower()
                if "account" in cl or "type" in cl:
                    name_i = j
                elif "balance" in cl or "tier" in cl:
                    tier_i = j
                elif "apy" in cl or "yield" in cl:
                    apy_i = j
                elif "dividend" in cl:
                    rate_i = j
            # single-column product name from caption
            for row in rows:
                name = row[name_i] if name_i < len(row) else ""
                if not name:
                    name = caption
                nl = name.lower()
                tier = row[tier_i] if tier_i is not None and tier_i < len(row) else ""
                apy = norm_pct(row[apy_i]) if apy_i is not None and apy_i < len(row) else None
                rate = norm_pct(row[rate_i]) if rate_i is not None and rate_i < len(row) else None
                tkey = _money_tier(tier)
                product = "other_savings"
                if "share savings" in nl and "business" not in nl:
                    product = "share_savings"
                elif "bright savings" in nl:
                    product = "bright_savings"
                elif "1st rate checking" in nl or "first rate checking" in nl:
                    product = "checking" if "business" not in nl else "biz_checking"
                elif "free checking" in nl:
                    product = "free_checking"
                elif "money market" in nl or "investor" in nl:
                    product = "money_market"
                elif "high-yield" in nl or "high yield" in nl:
                    product = "hy_savings"
                elif "you name it" in nl or "you-name-it" in nl:
                    product = "yni_savings"
                elif "holiday" in nl:
                    product = "holiday"
                elif "launchpad" in nl:
                    product = "launchpad"
                if apy:
                    add(
                        f"{product}|{tkey}|apy",
                        product,
                        "apy",
                        apy,
                        f"{name} ({tier}): {apy} APY",
                        f"{name} {tier} {apy}",
                    )
                if rate:
                    add(
                        f"{product}|{tkey}|rate",
                        product,
                        "rate",
                        rate,
                        f"{name} ({tier}): {rate} dividend rate",
                    )
            continue

        # Auto loans
        if "loan program" in h and "term" in h:
            for row in rows:
                if len(row) < 3:
                    continue
                prog, term, apr_s = row[0], row[1], row[2]
                apr = norm_pct(apr_s)
                months = _term_months(term)
                years_band = re.sub(r"\s+", " ", prog).strip()
                if apr and months:
                    add(
                        f"auto|{years_band.lower()}|{months}|apr",
                        "auto",
                        "apr",
                        apr,
                        f"{prog}, {term}: {apr} APR",
                        f"{prog} {term} {apr}",
                    )
            continue

        # Mortgage
        if "program" in h and "apr" in h and ("rate" in h or "points" in h):
            for row in rows:
                if len(row) < 2:
                    continue
                prog = row[0]
                rate = norm_pct(row[1] if len(row) > 1 else "")
                apr = None
                for cell in row:
                    if "apr" in header[row.index(cell)].lower() if cell in row and row.index(cell) < len(header) else False:
                        pass
                # APR column
                for j, col in enumerate(header):
                    if col.lower().strip() == "apr" and j < len(row):
                        apr = norm_pct(row[j])
                years = _term_years(prog)
                pl = prog.lower()
                purpose = "refi" if "refinance" in pl else "purchase" if "purchase" in pl else "home"
                amount = ""
                if "100,000" in prog or "100000" in prog.replace(",", ""):
                    amount = "100k"
                elif "832,750" in prog or "832750" in prog.replace(",", ""):
                    amount = "832k"
                elif "300,000" in prog or "300000" in prog.replace(",", ""):
                    amount = "300k"
                elif "200,000" in prog or "200000" in prog.replace(",", ""):
                    amount = "200k"
                if years and rate:
                    add(
                        f"mortgage|{purpose}|{years}|{amount}|rate",
                        "mortgage",
                        "rate",
                        rate,
                        f"{prog}: {rate} rate" + (f" / {apr} APR" if apr else ""),
                        prog,
                    )
                if years and apr:
                    add(
                        f"mortgage|{purpose}|{years}|{amount}|apr",
                        "mortgage",
                        "apr",
                        apr,
                        f"{prog}: {apr} APR",
                    )
            continue

        # Personal loans: Term | APR
        if ("months" in h or "term" in h) and "apr" in h and "loan program" not in h and "program" not in h:
            # avoid matching random tables
            if "personal" in cap or "payment example" in md[max(0, md.find(header[0]) - 200) : md.find(header[0]) + 50].lower() if header else False:
                pass
            for row in rows:
                if len(row) < 2:
                    continue
                months = _term_months(row[0])
                apr = norm_pct(row[1])
                if months and apr and months in {"12", "24", "36", "48", "60", "72"}:
                    # personal loan rates are typically 8-18%
                    try:
                        v = float(apr.rstrip("%"))
                    except ValueError:
                        continue
                    if 7 <= v <= 25:
                        add(
                            f"ploan|{months}|apr",
                            "personal_loan",
                            "apr",
                            apr,
                            f"{months}-month personal loan: {apr} APR",
                        )
            continue

        # Credit cards: Card Type | APR
        if "card" in h and "apr" in h:
            for row in rows:
                if len(row) < 2:
                    continue
                name, apr_s = row[0], row[1]
                apr = norm_pct(apr_s)
                if not apr:
                    continue
                nl = name.lower()
                slug = re.sub(r"[^a-z0-9]+", "_", nl).strip("_")
                add(f"card|{slug}|apr", "credit_card", "apr", apr, f"{name}: {apr} APR", name)
            continue

    # Prose certificates (selftest + stray lines)
    for rx in (PROSE_CD_RE2, PROSE_CD_RE):
        for m in rx.finditer(md):
            months, apy_s = m.group(1), m.group(2)
            jumbo = "jumbo" if "jumbo" in m.group(0).lower() else "standard"
            a = 0 if expired else auth
            apy = norm_pct(apy_s + "%")
            add(
                f"cd|{months}|{jumbo}|apy",
                "certificate",
                "apy",
                apy or (apy_s + "%"),
                f"{months}-month certificate: {apy_s}% APY",
                m.group(0)[:200],
                authority=a,
            )

    # Lost debit card fee
    for m in FEE_RE.finditer(md):
        add("fee|lost_debit", "fee", "usd", f"${m.group(1)}", f"Lost debit card replacement: ${m.group(1)}")

    # Routing
    if ROUTING_RE.search(md) and auth >= 5:
        add("routing", "routing", "number", "273974581", "Routing number: 273974581")

    # Phone
    if PHONE_RE.search(md) and auth >= 5:
        add("phone", "phone", "number", "800-373-7600", "Phone: 800-373-7600")

    # Join URL
    if "join.dupaco.com" in md.lower() and ("/about/join" in url.lower() or auth >= 7):
        add("url|join", "join", "url", "https://join.dupaco.com/", "Join online at https://join.dupaco.com/")

    # CD rates URL — official savings page
    if "/personal/savings-account" in url.lower():
        add(
            "url|cd_rates",
            "cd_rates_url",
            "url",
            "https://www.dupaco.com/personal/savings-account#rates",
            "Certificate rates: https://www.dupaco.com/personal/savings-account#rates",
        )

    # Locator
    if url.rstrip("/").lower().endswith("dupaco.com/contact") or url.rstrip("/").lower().endswith("/contact"):
        add(
            "url|locator",
            "locator_url",
            "url",
            "https://www.dupaco.com/contact",
            "Branch and ATM locator: https://www.dupaco.com/contact",
        )

    # Branch count
    for rx in (BRANCH_COUNT_RE, BRANCH_COUNT_RE2):
        m = rx.search(md)
        if m:
            add(
                "branch_count",
                "branch_count",
                "count",
                m.group(1),
                f"{m.group(1)} branch office locations",
                m.group(0),
            )

    # Galena
    m = GALENA_RE.search(md)
    if m:
        add(
            "branch|galena|address",
            "branch_address",
            "address",
            m.group(1),
            f"Galena Branch: {m.group(1)}",
        )

    # Hy-Vee
    for rx in (HYVEE_RE, HYVEE_RE2):
        m = rx.search(md)
        if m:
            add(
                "hyvee|close",
                "hyvee",
                "date",
                "March 31, 2026",
                "The Hy-Vee branch was scheduled to close March 31, 2026.",
            )
            break
    if "hy-vee" in md.lower() and KEYWEST_RE.search(md) and SYCAMORE_RE.search(md):
        add(
            "hyvee|redirect",
            "hyvee",
            "branches",
            "Key West and Sycamore",
            "Hy-Vee branch members can use the Key West and Sycamore Street branches.",
        )

    # Forbes
    if FORBES_FIFTH_RE.search(md) or ("fifth time" in md.lower() and "forbes" in md.lower()):
        add("forbes", "forbes", "count", "fifth", "Forbes has recognized Dupaco a fifth time as a top / Best-in-State credit union.")

    # Home$tart
    m = HOMESTART_RE.search(md)
    if m or ("home$tart" in md.lower() and "15,000" in md):
        add(
            "homestart",
            "homestart",
            "usd",
            "15000",
            "Home$tart (FHLB) provides up to $15,000 toward down payment and closing costs for first-time homebuyers.",
        )

    # VTO
    m = VTO_RE.search(md)
    if m:
        add("vto", "vto", "count", "294", "294 Dupaco employees used Volunteer Time Off in 2023.")

    # Membership
    if LIVE_WORK_RE.search(md) and IOWA_RE.search(md) and ILLINOIS_RE.search(md) and WISCONSIN_RE.search(md):
        add(
            "membership",
            "membership",
            "states",
            "Iowa Illinois Wisconsin",
            "People who live or work in Dupaco's charter area of counties in Iowa, Illinois and Wisconsin.",
        )

    # Mobile wallets
    if APPLE_RE.search(md) and GOOGLE_RE.search(md) and SAMSUNG_RE.search(md) and auth >= 3:
        add(
            "mobile_wallet",
            "mobile_wallet",
            "list",
            "Apple Pay, Google Pay, Samsung Pay",
            "Yes — add Dupaco debit and credit cards to Apple Pay, Google Pay, or Samsung Pay; you can set a default.",
        )

    # Student loans
    if "/personal/loans/student" in url.lower() or (
        "student loan" in md.lower() and ORIGINATION_RE.search(md) and STUDENT_FLEX_RE.search(md) and auth >= 7
    ):
        add(
            "student_loan",
            "student_loan",
            "desc",
            "student loan",
            "Dupaco offers student loans (new or refinance) with flexible repayment, $0 origination fees, and no prepayment penalties.",
        )

    # Hours
    if HOURS_BLOCK_RE.search(md) or ("8:30 a.m." in md.lower() and "12:30" in md and "lobby" in md.lower()):
        add(
            "hours|lobby|typical",
            "hours_lobby",
            "text",
            "8:30",
            "Typical lobby hours: Monday–Thursday 8:30 a.m.–5 p.m., Friday 8:30 a.m.–6 p.m., Saturday 8:30 a.m.–12:30 p.m., Sunday closed. Hours vary by branch — which branch, or all branches?",
        )
    if NINE_FIVE_RE.search(md) and "lobby" in md.lower():
        add(
            "hours|lobby|alt",
            "hours_lobby_alt",
            "text",
            "9 a.m.",
            "Some branches use Monday–Friday 9 a.m.–5 p.m. with Saturday and Sunday closed.",
        )
    if DRIVEUP_RE.search(md) or re.search(r"Drive-up\s*\n\s*Monday-Friday:\s*8 a.m.", md):
        add(
            "hours|driveup",
            "hours_driveup",
            "text",
            "8 a.m.",
            "Drive-up hours at most branches: Monday–Friday 8 a.m.–6 p.m.; Saturday varies (9 a.m.–noon or 8:30 a.m.–12:30 p.m.); Sunday ATM only. Ask which branch for exact hours.",
        )
    if NOON_SAT_RE.search(md):
        add(
            "hours|noon",
            "hours_noon",
            "text",
            "noon",
            "Some Saturday schedules run 9 a.m.–noon.",
        )

    # Credit card APRs from prose (personal cards)
    if "/personal/credit-cards" in url.lower():
        m = re.search(r"Platinum Visa.{0,200}?(\d+\.\d+)%[–-](\d+\.\d+)%\s*APR", md, re.I | re.S)
        if m:
            add("card|platinum_visa|apr_low", "credit_card", "apr", norm_pct(m.group(1) + "%") or m.group(1) + "%",
                f"Platinum Visa standard APR {m.group(1)}%–{m.group(2)}%", "Platinum Visa")
            add("card|platinum_visa|apr_high", "credit_card", "apr_high", norm_pct(m.group(2) + "%") or m.group(2) + "%",
                f"Platinum Visa up to {m.group(2)}% APR")
        m = re.search(r"Rewards Visa.{0,200}?(\d+\.\d+)%[–-](\d+\.\d+)%\s*APR", md, re.I | re.S)
        if m:
            add("card|rewards_visa|apr_low", "credit_card", "apr", norm_pct(m.group(1) + "%") or m.group(1) + "%",
                f"Rewards Visa {m.group(1)}%–{m.group(2)}% APR", "Rewards Visa")
        if re.search(r"Business Platinum", md, re.I):
            pass

    if "/business/credit-cards" in url.lower():
        m = re.search(r"Business Platinum Visa.{0,80}?(\d+\.\d+)\s*%", md, re.I | re.S)
        if m:
            add("card|business_platinum_visa|apr", "credit_card", "apr", norm_pct(m.group(1) + "%") or m.group(1) + "%",
                f"Business Platinum Visa variable {m.group(1)}% APR", "Business Platinum Visa")
        m = re.search(r"Business Rewards Visa.{0,80}?(\d+\.\d+)\s*%", md, re.I | re.S)
        if m:
            add("card|business_rewards_visa|apr", "credit_card", "apr", norm_pct(m.group(1) + "%") or m.group(1) + "%",
                f"Business Rewards Visa variable {m.group(1)}% APR", "Business Rewards Visa")

    # Contact homepage hours mention
    if url.rstrip("/").lower() in {"https://www.dupaco.com", "https://www.dupaco.com/"} or url.rstrip("/").endswith("/contact"):
        if "8:30" in md:
            add(
                "hours|lobby|typical",
                "hours_lobby",
                "text",
                "8:30",
                "Typical lobby hours include 8:30 a.m. openings (Mon–Thu 8:30 a.m.–5 p.m., Fri 8:30 a.m.–6 p.m., Sat 8:30 a.m.–12:30 p.m. at many branches). Hours vary — which branch, or all branches?",
            )

    return facts
