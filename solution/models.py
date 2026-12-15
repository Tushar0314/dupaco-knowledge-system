"""Local copies of the harness contract types.

The scorer accepts any object with these fields, so the submission does not
depend on being nested inside the participant kit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Source:
    url: str
    snapshot_id: Optional[str] = None
    quote: Optional[str] = None


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
    confident: bool = True
    conflict_note: Optional[str] = None


@dataclass
class Conflict:
    topic: str
    values: list[str]
    sources: list[Source]
    resolution: Optional[str] = None
    reason: Optional[str] = None


@dataclass
class Fact:
    key: str
    product: str
    metric: str
    value: str
    display: str
    url: str
    snapshot_id: str
    taken_on: str
    authority: int
    quote: str = ""
    fetched_at: str = ""
