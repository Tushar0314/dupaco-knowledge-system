"""Shared helpers for the test suites (stdlib only)."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOLUTION = os.path.join(ROOT, "solution")
if SOLUTION not in sys.path:
    sys.path.insert(0, SOLUTION)

import solution  # noqa: E402
from textutil import norm_space, strip_md  # noqa: E402


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    markdown: str
    fetched_at: str


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    taken_on: str
    pages: list = field(default_factory=list)


def snapshot(sid: str, taken_on: str, pages: dict) -> Snapshot:
    """pages: {path: (title, markdown)}; synthetic content under the site's host name."""
    return Snapshot(sid, taken_on, [
        Page("https://www.dupaco.com" + path, title, md, taken_on + "T00:00:00Z")
        for path, (title, md) in pages.items()
    ])


def build(*snaps: Snapshot):
    ks = solution.build()
    for s in sorted(snaps, key=lambda s: s.taken_on):
        ks.ingest(s)
    return ks


def numbers(text: str) -> set:
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def _norm(s: str) -> str:
    return norm_space(strip_md(s or "")).replace("\\", "")


def assert_grounded(test, ks, ans):
    """Every cited source exists in the cited snapshot and its quote is verbatim page text."""
    for s in ans.sources:
        pages = {p.url: p for p in ks.pages.get(s.snapshot_id, [])}
        test.assertIn(s.url, pages, f"cited page {s.url} is not in snapshot {s.snapshot_id}")
        if s.quote:
            test.assertIn(_norm(s.quote), _norm(pages[s.url].markdown),
                          f"quote is not verbatim on {s.url}: {s.quote[:120]}")


def assert_refusal(test, ans, question: str):
    test.assertFalse(ans.confident, ans.text)
    test.assertEqual(ans.sources, [], ans.text)
    test.assertFalse(numbers(ans.text) - numbers(question), f"refusal adds numbers: {ans.text}")
