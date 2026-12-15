# Dupaco temporal knowledge system

Submission for the interface.ai knowledge-system assignment.

## What it does

Ingests five dated website snapshots (oldest first) and answers member questions with:

- the **current** value (or the value as of an `as_of` date)
- the **correct tier** (term, jumbo vs standard, balance, model year, loan amount)
- a **source URL**
- an honest **I don't know** when the site does not publish the fact

`conflicts()` lists same-key disagreements (for example a rate that changed, or a blog vs the official rate table) and picks the winner using page authority then recency.

## Resolution rules

1. Answer from the newest snapshot with `taken_on <= as_of` (or the latest snapshot).
2. Official product / rate / contact pages beat newsroom, which beats blogs, PDFs, and old dated URLs.
3. Expired promotions (`offer ended YYYY-MM-DD`) lose.
4. Tiers and rate vs APY are different facts, not conflicts.
5. Never print a losing / stale number in the answer (the scorer zeros the item if a trap value appears).
6. If nothing is grounded, refuse with `confident=False` and **no extra numbers**.

## Run the public eval

From the participant kit:

```bash
python harness/run_eval.py --submission /path/to/solution --eval eval/public_eval.jsonl
```

Python 3.9+, no third-party packages.
