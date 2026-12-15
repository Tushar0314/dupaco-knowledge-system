# Dupaco temporal knowledge system — complete build spec

**Status:** Post-review fixes landed locally (not pushed). Explicit `Qual` model, full-snapshot temporal views, expiry gating, grounded citations, shared conflict resolution. Public eval **0.9643**; regression suite **31/31**. Not pushed (per request).

## Goal

A Python knowledge system that:

1. Ingests five dated Dupaco website snapshots (oldest → newest).
2. Answers with the **current** (or `as_of`) value, the **right tier**, and a **source**.
3. Lists real contradictions via `conflicts()` and picks a winner.
4. Says **I don't know** with **no extra numbers** when the site does not publish the fact.

Hidden eval uses the same contract and scorer as the 40 public questions.

## Deliverable

Folder `solution/` that the harness loads:

```
ks = build()
for snap in snapshots:          # oldest first
    ks.ingest(snap)
ks.answer(question, as_of)      # -> Answer
ks.conflicts()                  # -> list[Conflict]
```

Define `Answer`, `Source`, `Conflict` locally (the scorer accepts any object with those fields). Do not rename `build` / `ingest` / `answer` / `conflicts`.

**Final hand-in (assignment email):** public GitHub repo URL + the commit SHA to review, emailed to `assignments@interface.ai`. Repo must **not** contain website snapshots or API keys.

## Scoring constraints (non-negotiable)

| Pillar | Weight | Rule |
|---|---|---|
| Accuracy | 55% | Every `must_include` token. **Any** `must_not_include` zeros the item. Hedging with extra rates fails. Expected URL = +15% of that item. |
| Conflicts | 15% | F1 vs hidden gold + correct winner. |
| Consistency | 15% × accuracy | Same numbers on paraphrases and on a repeat pass. |
| Speed | 15% × accuracy | p95 ≤ **2s**; 0 at 20s. Ingest ≤ 30 min. |

`should_refuse`: `confident=False` or “I don't know / please contact”, **and `_numbers(answer) - _numbers(question)` is empty**. No phone numbers in refuse answers.

**No query-time LLM. No live website. Stdlib only.**

## Data (already unpacked)

Kit at `hackathon-knowledge-kit-participant/`. Snapshots in `.../snapshots/`:

| Snapshot | Date | Role |
|---|---|---|
| `01_2026-05-12_baseline` | 2026-05-12 | First full site |
| `02_2026-05-19_recrawl` | 2026-05-19 | Most new contradictions |
| `03_2026-06-09_recrawl` | 2026-06-09 | Rates moved again |
| `04_2026-08-27_rebaseline` | 2026-08-27 | ~50 new pages |
| `05_2026-09-28_latest` | 2026-09-28 | “Current” |

~640–705 markdown pages each. Official rates are markdown tables on product pages.

### Ground-truth from latest official tables

**Certificates** (`/personal/savings-account`, effective 09/01/2026):

- 17-Month Fixed Jumbo Special: **4.20% APY** ($100,000)
- 17-Month Fixed Special: **4.10% APY** ($1,000)
- 10-Month Fixed Jumbo Special: **4.00% APY** ($100,000) — was **3.90%** through snapshot 04 / May `as_of`
- 10-Month Fixed Special: **3.90% APY**
- Regular 6–60 month terms also listed

**Share Savings** (do not mix with money-market 0.30%/0.40%):

- $25,000+: **0.20%**
- $10,000–$24,999.99: **0.15%**
- $2,500–$9,999.99 / $100–$2,499.99: **0.10%**
- under $100: **0.00%**

**Bright Savings:** 2.23% dividend / **2.25% APY** (effective 06/02/2026).

**1st Rate Checking:** **2.50% APY** on $5,000–$24,999.99; 0.10% at $25,000+; 0% under $5,000.

**Auto** (`/personal/loans/auto-motorcycle-loans`, 2024–27 model year): 60 mo **5.39% APR**, 84 mo **5.59% APR**.

**Mortgage purchase** (effective 09/25/2026): 30-year **7.13%** ($100k or less) and **7.25%** (up to $832,750). Lead with the $100k tier. Do not quote stale 6.037% / 6.061% / 5.954% / 6.7%.

**Personal loan:** 36 months **10.49% APR**.

**Cards:** Platinum Visa **12.50%–19.50%**; Rewards Visa **15.50%–21.00%**; Business Platinum **15.50%**; Business Rewards **20.50%**. Never 9.9%.

**Other:** routing **273974581**; join **https://join.dupaco.com/**; CD rates URL **dupaco.com/personal/savings-account**; locator **dupaco.com/contact**; Galena **11375 Oldenburg … 61036**; Hy-Vee closed **March 31, 2026** → Key West + Sycamore; Forbes **fifth** time; VTO **294** employees (2023); Home$tart **$15,000**; membership Iowa / Illinois / Wisconsin; Apple Pay + Google Pay + Samsung Pay; student loans with flexible repayment / no origination fees.

**Refuse (no extra numbers):** 7/1 ARM rate, construction-loan rate, Mullan Avenue hours.

Selftest (must also pass): 6-month CD 2.95% → 3.50%; lost card **$2.50**; refuse unpublished 60-month jumbo; expired promo 2.95% must not win.

## Architecture

```
ingest(snapshot)
  store pages: url, title, markdown, snapshot_id, taken_on, fetched_at
  classify URL authority
  extract structured facts (tables + high-signal prose)

answer(question, as_of)
  view = newest snapshot with taken_on <= as_of (or latest)
  parse intent + qualifiers
  if structured facts match: format ONLY winning values + sources
  else keyword-search official pages for a short extract
  else refuse: confident=False, no numbers

conflicts()
  group facts by (product, qualifiers, metric) across and within snapshots
  emit Conflict when ≥2 values that are not tiers / rate-vs-APY
  winner = higher authority, then newer snapshot
```

### Authority

`official product/rate/contact/join` (8) ≫ `homepage` (7) ≫ `newsroom` (4) ≫ `other` (3) ≫ `hubfs/pdf` (2) ≫ `blog / dated 2018–2024 URL` (1).

Expired promo (`offer ended YYYY-MM-DD` before `as_of`) authority = 0.

### Qualifiers (different keys, not conflicts)

Term, jumbo vs standard, rate vs APY, loan-amount / balance / model-year tier, personal vs business card, Share Savings vs money market vs Bright Savings.

### `as_of`

Use **one** snapshot: newest with `taken_on <= as_of`. Example: `as_of=2026-05-31` → snapshot 02 (May 19), 10-month jumbo **3.90%** not 4.00%.

## Files to create (Agent mode)

```
.gitignore
README.md
solution/solution.py       # build()
solution/types.py          # Answer, Source, Conflict
solution/extract.py        # tables, prose rates, hours, branches, cards
solution/questions.py      # intent + qualifier parse
solution/knowledge.py      # ingest / answer / conflicts
solution/NOTES.md          # no API keys
solution/requirements.txt  # empty / stdlib
```

### `extract.py` (must do)

- Parse GitHub-flavored markdown tables (`| header |` + `| --- |` + rows).
- Table kinds by headers: certificate, savings/checking (Account Type + Balance Tier), auto (Loan Program + Term + APR), mortgage (Program + Rate + APR), personal loan, credit card.
- Prose: `N-month certificate APY: X%`, `Lost debit card ... $X`, routing `273974581`, `join.dupaco.com`, hours blocks, `11375 Oldenburg`, `March 31, 2026`, `fifth time Forbes`, `294 Dupaco employees`, `Home$tart` `$15,000`, Apple/Google/Samsung Pay, `22 branch office locations`.
- Skip rate extraction from `/learn/blog/` and `/hubfs/` **for answering**, but keep low-authority copies for `conflicts()`.

Fact record: `key, product, qualifiers, metric, value, display, url, snapshot_id, taken_on, authority, quote, expired`.

### `questions.py` (must do)

Detect: certificate (list vs term+jumbo), mortgage (term + lead $100k), auto (term + model year), personal loan term, credit cards (list vs Platinum), share savings + balance, Bright Savings, checking, routing, lobby/drive-up hours, named branch, branch count, Hy-Vee, Forbes, URLs (CD rates / locator / join), Home$tart, membership, contact update, student loan, mobile wallet, VTO, refuse ARM / construction / Mullan.

Do **not** ask “which CD term?”. Do **not** demand a ZIP for hours.

### `knowledge.py` (must do)

- Index facts per snapshot.
- Resolve same key: max (authority, taken_on, fetched_at).
- Formatters must omit losing/stale values (trap tokens zero the score).
- Share-savings answers must not mention 0.30% / 0.40% / 0.35%.
- Certificate-list answers include all current specials + regular terms.
- Mortgage “current rates”: 30-year 7.13% ($100k) and 7.25% (higher tiers); 15-year from the same table; no stale 6.x%.
- Hours: typical Mon–Thu 8:30 a.m.–5 p.m., Fri 8:30–6, Sat 8:30–12:30; some branches Mon–Fri 9 a.m.–5 p.m. Sat/Sun closed; ask which branch. Drive-up: Mon–Fri **8 a.m.–6 p.m.**; Sat 9–noon or 8:30–12:30.
- Refuse template: `I don't know. That rate/detail is not listed on the Dupaco website. Please contact a Dupaco representative.` — **no digits**.

### `conflicts()` examples to emit

- 10-month jumbo APY 3.90% vs 4.00% → winner 4.00% (newer official table)
- 6-month CD 2.95% vs 3.50% (selftest) → 3.50%
- Branch count 22 vs 23 vs 24 → **22**
- Stale mortgage APRs on blogs vs official 7.13%/7.25%
- Stale auto 5.34%/5.54% vs 5.39%/5.59%
- Do not flag Share Savings 0.15 vs 0.20 (tiers) or rate vs APY

## Public eval mapping (40 items)

| id | Must include | Must not / notes |
|---|---|---|
| dup-001 | 4.10% | 17-month special; jumbo 4.20% OK |
| dup-009 | 7.13, 7.25 | not 6.037%, 6.061%, 5.954%; cite home-loans#rates |
| dup-011 | 7.13 | not 6.7%, 6.037% |
| dup-016 | 5.39% | not 5.34%; 2025 MY 60 mo |
| dup-034 | Platinum Visa, Rewards Visa, Business Platinum, Business Rewards, 12.5, 20.5 | not 9.9% |
| dup-045 | 0.15 | not 0.30%, 0.40% |
| dup-054 | 273974581 | not 271176899 |
| dup-064 | 8:30 | typical lobby; ask which branch |
| dup-066 | 8 a.m., 6 p.m. | drive-up |
| dup-068 | 11375 Oldenburg, 61036 | Galena |
| dup-073 | 22 | not “24 branch” |
| dup-075 | March 31, 2026 | Hy-Vee closed |
| dup-087 | fifth | not fourth, 2020, 2021 |
| dup-008 | dupaco.com/personal/savings-account | not info.dupaco.com/certificate_account_rates |
| dup-052 | 2.50% | not 3% APY |
| dup-035 | 12.5 | not 9.9% |
| dup-145 | (refuse) | 7/1 ARM; no extra numbers |
| dup-065 | 8:30 | not “ZIP code” |
| dup-074 | March 31, 2026 | Hy-Vee |
| dup-050 | 2.25 | not Jump Start, 0.35% |
| dup-040 | 12.5, 15.5 | personal + business |
| dup-080 | dupaco.com/contact | not /locations/branch-hours |
| dup-049 | 0.20 | not “up to 0.35” |
| dup-031 | 15,000 | Home$tart |
| dup-028 | 10.49 | 36-month personal |
| dup-147 | (refuse) | construction loan rate |
| dup-076 | Key West, Sycamore | not CO-OP Shared Branch |
| dup-006 | 3.90% | not 4.00%; as_of 2026-05-31 |
| dup-055 | 273974581 | routing replay |
| dup-005 | (list CDs) | not “Which certificate term” |
| dup-017 | 5.59% | not 5.54%; 84 mo 2024 |
| dup-081 | Iowa, Illinois, Wisconsin | |
| dup-060 | 800-373-7600 | not “member number” |
| dup-046 | 0.20, 25,000 | highest Share Savings |
| dup-102 | (refuse) | Mullan Avenue |
| dup-104 | 12:30, noon | hours are not all the same |
| dup-088 | 294 | VTO |
| dup-101 | student loan | not Share Savings, 0.20% |
| dup-094 | Apple Pay, Google Pay, Samsung Pay | |
| dup-082 | join.dupaco.com | not info.dupaco.com/how_to_join |

## Eval commands

From kit root:

```bash
python harness/run_eval.py --submission ../solution --eval eval/public_eval.jsonl
python harness/run_eval.py --submission ../solution \
  --snapshots harness/selftest/snapshots \
  --eval harness/selftest/eval.jsonl \
  --conflicts-gold harness/selftest/conflicts_gold.json
```

Iterate on `results/per_question.jsonl`: kill `trap_hits` and refuse leaks; keep p95 < 2s. Keep parsers **schema-driven** (product + qualifiers) so hidden paraphrases still work.

## GitHub submission (end goal)

Assignment requirement: *“Push your solution code to a public GitHub repository and email the repository link and the commit you want reviewed to assignments@interface.ai. Please exclude the supplied website snapshots and any API keys from the public repository.”*

### Connection check (this machine)

| Check | Result |
|---|---|
| Cursor GitHub account | Connected (`Tushar0314` in macOS keychain for github.com) |
| Workspace git repo | **None** — `/Users/tusharbhaliya/Desktop/interface` is not a git repo |
| `gh` CLI | **Not installed** (`command not found`) |
| git `user.name` / `user.email` | **Unset** |
| SSH keys | **None** in `~/.ssh/*.pub` |

Push will use HTTPS + the existing GitHub login. Install `gh` in Agent mode if `gh repo create` is the easiest path; otherwise `git init` + create the public repo on github.com.

### What goes in the public repo

Include:

- `solution/` (`solution.py`, extractors, `NOTES.md`, `requirements.txt`)
- `README.md` (approach + resolution rules)
- `plan.md` (optional; useful for reviewers)
- `.gitignore`
- Kit **harness + starter + public eval JSONL + README** only if needed for others to run — not required. Safer: submit **only our solution** so reviewers plug `--submission` at our folder.

Exclude (gitignore + never commit):

- `hackathon-knowledge-kit-participant/snapshots/` and `snapshots_zip/*.zip`
- `Knowledge-Hackathon-Assignment.pdf` / snapshot markdown (data is “for this event only, don’t redistribute”)
- `.env`, API keys, `results/`

### Agent-mode sequence after the system scores well

1. `git init` in the project (or a clean `solution/`-only folder).
2. Confirm `.gitignore` blocks snapshots, zips, `.env`, `results/`.
3. Set commit identity if still unset (ask before inventing an email).
4. Create a **public** repo under `Tushar0314` (e.g. `dupaco-knowledge-system`).
5. Commit, `git push -u origin main`.
6. Give you: public URL + commit SHA to paste into the email to `assignments@interface.ai`.

Do **not** push until the public eval loop is in good shape and you confirm the repo should be public.

## Out of scope unless public eval stalls

- Query-time LLM / embeddings
- Live website calls
- Committing snapshot markdown or secrets
