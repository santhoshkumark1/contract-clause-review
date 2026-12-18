"""Data models shared by the reviewer, the citation verifier and the eval scorer."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Status(str, Enum):
    COMPLIANT = "compliant"
    DEVIATION = "deviation"
    MISSING = "missing"


class RawFinding(BaseModel):
    """One finding exactly as the model returns it (before verification)."""

    clause_id: str = Field(description="Playbook clause id, e.g. 'liability_cap'.")
    status: Status
    risk: Risk
    quote: str = Field(
        description="Verbatim text copied from the contract that supports the finding. "
        "Empty string only when status is 'missing'."
    )
    explanation: str = Field(description="One or two sentences on why, referencing the playbook rule.")


class RawReview(BaseModel):
    """The model's structured output: exactly one finding per playbook clause."""

    findings: list[RawFinding]


class Citation(BaseModel):
    quote: str
    start: int
    end: int


class Finding(BaseModel):
    """A finding after deterministic checks against the source text."""

    clause_id: str
    status: Status
    risk: Risk
    explanation: str
    citation: Citation | None = None
    verified: bool
    issues: list[str] = Field(default_factory=list)


class Review(BaseModel):
    contract_id: str
    findings: list[Finding]

    @property
    def needs_human_review(self) -> bool:
        return any(not f.verified or f.risk is Risk.HIGH for f in self.findings)
