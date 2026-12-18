"""Deterministic checks on model output.

The model is asked to quote the contract verbatim. We never trust that quote:
it is located in the source text here, and findings whose evidence cannot be
found are marked unverified so a person looks at them.
"""
from __future__ import annotations

import re

from .models import Citation, Finding, RawFinding, RawReview, Review, Risk, Status

_QUOTE_CHARS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
MIN_QUOTE_CHARS = 12


def _normalise(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace and straighten quotes, keeping a map back to source offsets."""
    out: list[str] = []
    index: list[int] = []
    prev_space = False
    for i, ch in enumerate(text.translate(_QUOTE_CHARS)):
        if ch.isspace():
            if prev_space or not out:
                continue
            out.append(" ")
            index.append(i)
            prev_space = True
        else:
            out.append(ch.lower())
            index.append(i)
            prev_space = False
    return "".join(out), index


def locate_quote(source: str, quote: str) -> Citation | None:
    """Find `quote` in `source`, tolerant of whitespace, case and curly quotes."""
    needle, _ = _normalise(quote.strip())
    if len(needle) < MIN_QUOTE_CHARS:
        return None
    hay, index = _normalise(source)
    pos = hay.find(needle)
    if pos == -1:
        return None
    start = index[pos]
    end = index[pos + len(needle) - 1] + 1
    return Citation(quote=source[start:end], start=start, end=end)


def verify(contract_id: str, source: str, raw: RawReview, clause_ids: list[str]) -> Review:
    """Turn raw model findings into a Review, flagging anything that fails a check."""
    by_clause: dict[str, RawFinding] = {}
    findings: list[Finding] = []
    for rf in raw.findings:
        if rf.clause_id not in clause_ids:
            continue  # ignore clauses that are not in the playbook
        if rf.clause_id in by_clause:
            continue  # keep the first finding per clause
        by_clause[rf.clause_id] = rf

    for cid in clause_ids:
        rf = by_clause.get(cid)
        if rf is None:
            findings.append(
                Finding(
                    clause_id=cid,
                    status=Status.MISSING,
                    risk=Risk.HIGH,
                    explanation="Reviewer returned no finding for this clause.",
                    verified=False,
                    issues=["no finding returned"],
                )
            )
            continue
        findings.append(_verify_one(source, rf))
    return Review(contract_id=contract_id, findings=findings)


def _verify_one(source: str, rf: RawFinding) -> Finding:
    issues: list[str] = []
    citation = None
    if rf.status is Status.MISSING:
        if rf.quote.strip():
            issues.append("quote given for a clause marked missing")
            citation = locate_quote(source, rf.quote)
    else:
        citation = locate_quote(source, rf.quote)
        if citation is None:
            issues.append("quote not found in contract text")
    return Finding(
        clause_id=rf.clause_id,
        status=rf.status,
        risk=rf.risk,
        explanation=rf.explanation,
        citation=citation,
        verified=not issues,
        issues=issues,
    )


_SECTION = re.compile(r"^\s*(\d+(?:\.\d+)*)[.)]?\s", re.MULTILINE)


def section_of(source: str, offset: int) -> str | None:
    """Return the numbered section (e.g. '7.2') that contains `offset`, if any."""
    current = None
    for m in _SECTION.finditer(source):
        if m.start() > offset:
            break
        current = m.group(1)
    return current
