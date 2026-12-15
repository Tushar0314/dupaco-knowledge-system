# Notes

No API keys are required. Dependencies: Python 3.9+ standard library only
(`requirements.txt` is empty of third-party packages).

## Extraction

On `ingest`, every page is classified (official product/rate, home, landing,
newsroom, learn, blog, document, archive, calculator) and given an authority
score. Markdown tables and high-signal prose are turned into `Fact` records with
an explicit `Qual` (segment, wrapper, term, jumbo/special, purpose, model-year
band, balance band, loan-amount band). Metrics are kept separate: `apy`,
`dividend_rate`, `interest_rate`, `apr`, `intro_apr`. Each fact stores the
verbatim source line as `quote`, plus optional `effective` / `expires` dates
parsed from nearby “rates effective …” / “offer ended …” text.

## Current and as_of semantics

A snapshot is treated as the **full website** on `taken_on`. The view for a
reference date `D` is:

1. Choose the newest snapshot with `taken_on <= D` (if `as_of` is omitted, `D`
   is the newest snapshot’s date).
2. Use **only** pages and facts from that snapshot. URLs missing from it are
   gone — they are not carried forward from older crawls.
3. Drop facts that are not `valid_on(D)` (effective in the future, or expired
   on or before `D`).
4. If `D` is earlier than every snapshot, refuse.

Dates between two crawls use the earlier crawl (the site as last observed).
Dates after the newest crawl still use the newest crawl (we have no later
evidence). The same rules apply to every answer path and to conflict winners
that describe “what is current.”

## Authority and qualifiers

Official product/rate pages outrank landing pages, press releases, learning
articles, blogs, and PDFs. Ranking also prefers a newer stated effective date,
then crawl date, then how many pages agree. Different qualifiers (6-month vs
12-month, jumbo vs standard, purchase vs refinance, model-year band, balance
tier, loan-amount tier, rate vs APY) are different facts, not conflicts. Asking
for a dividend rate does not return an APY. Unsupported model years and missing
tiers refuse instead of falling back to a nearby band.

## Expiration

Expired promotions remain in the store for conflict analysis but are ineligible
for answers on dates after their expiry — even if the page was still present in
the crawl. If every candidate for a request is expired, the system refuses.

The same effective / expiry rules apply to **raw retrieved passages** and
product-page paragraphs, not only structured facts. Validity dates are scoped
to the offer or section that states them, so an expired promo does not wipe
unrelated live copy on the same page. Historical `as_of` dates still surface an
offer when it was in force.

## Qualifiers and metrics

Negative qualifiers are parsed before positive keyword matches: `non-jumbo`,
`non jumbo`, `not jumbo`, and `standard` / `regular` select the non-jumbo tier;
bare `jumbo` still selects jumbo. Mentions of both jumbo and standard leave the
tier unspecified so the answer can clarify instead of guessing.

Requested metrics can be excluded with phrasing like “dividend rate, not APY”
or “APY, not dividend rate.” Explicit requests for both metrics still return
both.

## Refusal and citations

Keyword overlap alone is not treated as evidence. Finding a product page by
title is not enough to answer a specific property, amount, condition, or
procedure question — the passage must support that ask. Product-availability
questions (“Do you offer …?”) may still confirm the product exists. Retrieval
requires content coverage of the question’s terms; quantity questions require
Dupaco-authored pages. Confident answers always include sources. Citations are
pages that actually appear in the selected snapshot and whose quotes are
verbatim excerpts. Canonical marketing URLs are not injected unless that page
was used as evidence.

## Conflicts

`conflicts()` uses the same fact identity and `pick` / `pick_statement` ranking
as `answer()`. It reports value disagreements for the same product/metric/qual
(with model-year bands clustered by overlap against the current authoritative
bands), including historical changes and expired-vs-current cases. Reasons name
the losing evidence (older effective date, lower-authority page, expired, or
removed after a given snapshot). There is no topic whitelist and no hard cap
that silently drops conflicts.

## Running

```bash
python harness/run_eval.py --submission ../solution --eval eval/public_eval.jsonl
python -m unittest discover -s tests -v
```
