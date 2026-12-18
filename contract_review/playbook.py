"""Load the clause playbook (the rules a contract is reviewed against)."""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

DEFAULT_PLAYBOOK = Path(__file__).resolve().parent.parent / "data" / "playbook.json"


class Clause(BaseModel):
    id: str
    name: str
    standard: str
    high_risk_if: str


class Playbook(BaseModel):
    clauses: list[Clause]

    @property
    def clause_ids(self) -> list[str]:
        return [c.id for c in self.clauses]

    def render(self) -> str:
        lines = []
        for c in self.clauses:
            lines.append(
                f"- id: {c.id}\n  name: {c.name}\n  standard: {c.standard}\n  high risk if: {c.high_risk_if}"
            )
        return "\n".join(lines)


def load_playbook(path: Path = DEFAULT_PLAYBOOK) -> Playbook:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    playbook = Playbook.model_validate(data)
    ids = playbook.clause_ids
    if len(ids) != len(set(ids)):
        raise ValueError("playbook clause ids must be unique")
    if not ids:
        raise ValueError("playbook has no clauses")
    return playbook
