from contract_review.citations import locate_quote, section_of, verify
from contract_review.models import RawFinding, RawReview, Risk, Status

SOURCE = "1. Scope.\n2. Payment.\n2.1 Buyer will pay   each invoice\nwithin forty-five (45) days of receipt.\n"


def test_locate_exact_quote_returns_source_offsets():
    quote = "Buyer will pay   each invoice"
    c = locate_quote(SOURCE, quote)
    assert c is not None
    assert SOURCE[c.start:c.end] == c.quote == quote


def test_locate_tolerates_whitespace_case_and_curly_quotes():
    src = "Provider's total liability shall not exceed US$5,000."
    c = locate_quote(src, "PROVIDER\u2019S   total\nliability shall not exceed")
    assert c is not None
    assert c.quote == "Provider's total liability shall not exceed"


def test_paraphrase_is_not_found():
    assert locate_quote(SOURCE, "Buyer pays invoices within 45 days") is None


def test_quote_too_short_is_rejected():
    assert locate_quote(SOURCE, "Buyer") is None
    assert locate_quote(SOURCE, "   ") is None


def test_section_of_finds_enclosing_numbered_section():
    off = SOURCE.index("forty-five")
    assert section_of(SOURCE, off) == "2.1"
    assert section_of("no numbering here", 3) is None


def _rf(clause, status="compliant", risk="low", quote="Buyer will pay each invoice"):
    return RawFinding(clause_id=clause, status=status, risk=risk, quote=quote, explanation="x")


def test_verify_fills_missing_clause_and_drops_unknown_and_duplicates():
    raw = RawReview(findings=[
        _rf("payment_terms"),
        _rf("payment_terms", status="deviation"),  # duplicate: ignored
        _rf("made_up_clause"),                     # not in playbook: ignored
    ])
    review = verify("c1", SOURCE, raw, ["payment_terms", "termination"])
    assert [f.clause_id for f in review.findings] == ["payment_terms", "termination"]
    pay, term = review.findings
    assert pay.status is Status.COMPLIANT and pay.verified
    assert term.verified is False
    assert term.risk is Risk.HIGH
    assert "no finding returned" in term.issues
    assert review.needs_human_review


def test_verify_flags_fabricated_quote():
    raw = RawReview(findings=[_rf("payment_terms", quote="Buyer shall pay within 10 days of invoice")])
    f = verify("c1", SOURCE, raw, ["payment_terms"]).findings[0]
    assert not f.verified
    assert f.citation is None
    assert f.issues == ["quote not found in contract text"]


def test_missing_status_with_empty_quote_is_verified():
    raw = RawReview(findings=[_rf("liability_cap", status="missing", risk="medium", quote="")])
    f = verify("c1", SOURCE, raw, ["liability_cap"]).findings[0]
    assert f.verified and f.citation is None


def test_missing_status_with_a_quote_is_flagged():
    raw = RawReview(findings=[_rf("liability_cap", status="missing", risk="medium")])
    f = verify("c1", SOURCE, raw, ["liability_cap"]).findings[0]
    assert not f.verified
    assert "quote given for a clause marked missing" in f.issues


def test_clean_low_risk_review_does_not_need_human():
    raw = RawReview(findings=[_rf("payment_terms")])
    assert not verify("c1", SOURCE, raw, ["payment_terms"]).needs_human_review
