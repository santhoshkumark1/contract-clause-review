import json

import pytest

from contract_review import cli
from contract_review.citations import verify
from contract_review.models import RawReview
from contract_review.scoring import build_report, score_review

SRC = "4.1 Buyer may terminate for convenience on sixty (60) days' written notice. 5. Other terms apply here."
LABELS = {
    "termination": {"status": "compliant", "risk": "low", "evidence": "terminate for convenience on sixty (60) days"},
    "liability_cap": {"status": "missing", "risk": "medium", "evidence": None},
}


def review_of(findings):
    return verify("c1", SRC, RawReview.model_validate({"findings": findings}), list(LABELS))


def test_perfect_review_scores_full_marks():
    r = review_of([
        {"clause_id": "termination", "status": "compliant", "risk": "low",
         "quote": "Buyer may terminate for convenience on sixty (60) days' written notice.", "explanation": "ok"},
        {"clause_id": "liability_cap", "status": "missing", "risk": "medium", "quote": "", "explanation": "none"},
    ])
    scores = score_review(r, LABELS, SRC)
    assert all(s.passed for s in scores)
    report = build_report(scores, {"c1": LABELS}, {"c1": r})
    assert report.pass_rate == 1.0 and report.high_risk_recall == 1.0


def test_wrong_citation_status_and_risk_are_each_scored():
    r = review_of([
        {"clause_id": "termination", "status": "deviation", "risk": "high",
         "quote": "Other terms apply here.", "explanation": "wrong place"},
    ])
    t, cap = score_review(r, LABELS, SRC)
    assert (t.status_ok, t.risk_ok, t.citation_ok) == (False, False, False)
    # liability_cap was not returned: verifier fills it as missing/high, so status ok, risk wrong
    assert cap.status_ok and not cap.risk_ok and cap.citation_ok and not cap.verified


def test_label_evidence_must_exist_in_contract():
    r = review_of([])
    with pytest.raises(ValueError, match="not found"):
        score_review(r, {"termination": {"status": "compliant", "risk": "low", "evidence": "nowhere in text at all"}}, SRC)


def test_high_risk_recall_counts_misses():
    labels = {"termination": {"status": "deviation", "risk": "high", "evidence": "terminate for convenience on sixty (60) days"}}
    r = verify("c1", SRC, RawReview.model_validate({"findings": [
        {"clause_id": "termination", "status": "deviation", "risk": "medium",
         "quote": "Buyer may terminate for convenience", "explanation": "x"}]}), ["termination"])
    report = build_report(score_review(r, labels, SRC), {"c1": labels}, {"c1": r})
    assert report.high_risk_recall == 0.0


def test_offline_eval_runs_and_meets_threshold(capsys):
    assert cli.main(["eval"]) == 0
    out = capsys.readouterr().out
    assert "clauses scored      : 20" in out
    assert "full-clause pass    : 90%" in out


def test_eval_fails_below_threshold():
    assert cli.main(["eval", "--threshold", "0.95"]) == 2


def test_review_json_output_and_unverified_flag(capsys):
    assert cli.main(["review", "ostrander_cleaning", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    pay = next(f for f in data[0]["findings"] if f["clause_id"] == "payment_terms")
    assert pay["verified"] is False


def test_review_unknown_contract_returns_error(capsys):
    assert cli.main(["review", "does_not_exist"]) == 1
    assert "not found" in capsys.readouterr().err


def test_all_labels_have_contracts_and_fixtures():
    labels = json.loads(cli.LABELS.read_text())
    for cid, clauses in labels.items():
        assert (cli.CONTRACTS / f"{cid}.txt").exists()
        assert (cli.FIXTURES / f"{cid}.json").exists()
        assert set(clauses) == {"liability_cap", "termination", "auto_renewal", "payment_terms"}
