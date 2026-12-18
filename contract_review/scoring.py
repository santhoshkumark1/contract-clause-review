"""Score reviews against labelled expected findings."""
from __future__ import annotations

from dataclasses import dataclass, field

from .citations import locate_quote
from .models import Review, Status


@dataclass
class ClauseScore:
    contract_id: str
    clause_id: str
    status_ok: bool
    risk_ok: bool
    citation_ok: bool
    verified: bool

    @property
    def passed(self) -> bool:
        return self.status_ok and self.risk_ok and self.citation_ok


@dataclass
class EvalReport:
    scores: list[ClauseScore] = field(default_factory=list)
    high_risk_recall: float = 1.0  # share of high-risk labels the reviewer also called high

    def _rate(self, attr: str) -> float:
        if not self.scores:
            return 0.0
        return sum(getattr(s, attr) for s in self.scores) / len(self.scores)

    @property
    def status_accuracy(self) -> float:
        return self._rate("status_ok")

    @property
    def risk_accuracy(self) -> float:
        return self._rate("risk_ok")

    @property
    def citation_accuracy(self) -> float:
        return self._rate("citation_ok")

    @property
    def pass_rate(self) -> float:
        return self._rate("passed")


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def score_review(review: Review, labels: dict, source: str) -> list[ClauseScore]:
    """Compare one Review with its labels. `labels` maps clause_id -> {status, risk, evidence}."""
    by_clause = {f.clause_id: f for f in review.findings}
    scores = []
    for clause_id, exp in labels.items():
        f = by_clause.get(clause_id)
        if f is None:
            scores.append(ClauseScore(review.contract_id, clause_id, False, False, False, False))
            continue
        evidence = exp.get("evidence")
        if evidence is None:
            citation_ok = f.citation is None
        else:
            span = locate_quote(source, evidence)
            if span is None:
                raise ValueError(f"label evidence for {review.contract_id}/{clause_id} not found in contract")
            citation_ok = f.citation is not None and _overlaps(
                (f.citation.start, f.citation.end), (span.start, span.end)
            )
        scores.append(
            ClauseScore(
                contract_id=review.contract_id,
                clause_id=clause_id,
                status_ok=f.status == Status(exp["status"]),
                risk_ok=f.risk.value == exp["risk"],
                citation_ok=citation_ok,
                verified=f.verified,
            )
        )
    return scores


def build_report(scores: list[ClauseScore], labels_by_contract: dict, reviews: dict[str, Review]) -> EvalReport:
    high_total = high_hit = 0
    for cid, labels in labels_by_contract.items():
        review = reviews.get(cid)
        found = {f.clause_id: f for f in review.findings} if review else {}
        for clause_id, exp in labels.items():
            if exp["risk"] == "high":
                high_total += 1
                f = found.get(clause_id)
                if f is not None and f.risk.value == "high":
                    high_hit += 1
    return EvalReport(scores=scores, high_risk_recall=high_hit / high_total if high_total else 1.0)
