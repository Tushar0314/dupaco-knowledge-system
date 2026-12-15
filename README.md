# Dupaco temporal knowledge system

Submission for the interface.ai Software Engineer II assignment: a knowledge
system that answers credit-union member questions from dated website snapshots.

## Contract

`solution/solution.py` exposes `build()` → object with:

| Method | Behavior |
|---|---|
| `ingest(snapshot)` | Learn from one full-site crawl (oldest → newest). |
| `answer(question, as_of=None)` | Current truth, or truth as of an ISO date. |
| `conflicts()` | Real contradictions with a resolved winner and reason. |

## Behavior (summary)

- **View:** newest snapshot with `taken_on <= as_of` (or latest). That snapshot is
  the whole site; missing URLs are not filled from older crawls.
- **Validity:** facts outside their effective/expiry window are ineligible for
  answers on that date.
- **Qualifiers:** term, jumbo/standard, personal/business, purchase/refinance,
  model year, balance, loan amount, and metric (APY vs dividend/interest rate vs
  APR) are first-class. Unsupported tiers refuse.
- **Authority:** official product/rate pages beat newsroom, blogs, and PDFs.
- **Refusal:** no confident answer without grounded sources; no invented numbers.
- **Conflicts:** same identity and ranking as `answer()`, with specific reasons.

See [`solution/NOTES.md`](solution/NOTES.md) for the full policy.

## Layout

```
solution/           submission folder (point the harness --submission here)
tests/              synthetic + supplied-snapshot regression tests
```

## Eval

From the participant kit (after snapshots are unpacked):

```bash
python harness/run_eval.py --submission /path/to/solution --eval eval/public_eval.jsonl
```

Local regressions:

```bash
python -m unittest discover -s tests -v
```

Python 3.9+, standard library only. No API keys. Do not commit snapshot markdown
or API keys.
