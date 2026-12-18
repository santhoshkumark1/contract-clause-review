import json
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest

from contract_review.models import RawReview
from contract_review.playbook import load_playbook
from contract_review.reviewer import (
    MODEL,
    ClaudeReviewer,
    FixtureReviewer,
    ReviewError,
    build_user_message,
    review_contract,
)

TEXT = "5.1 Supplier's aggregate liability will not exceed the fees paid in the twelve (12) months before the claim."
GOOD = RawReview.model_validate({"findings": [{
    "clause_id": "liability_cap", "status": "compliant", "risk": "low",
    "quote": "aggregate liability will not exceed the fees paid in the twelve (12) months",
    "explanation": "12-month cap.",
}]})


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def fake_client(**kw):
    return SimpleNamespace(messages=FakeMessages(**kw))


def test_claude_reviewer_sends_playbook_contract_and_schema(playbook):
    client = fake_client(response=SimpleNamespace(stop_reason="end_turn", parsed_output=GOOD))
    raw = ClaudeReviewer(client=client).raw_review("c1", TEXT, playbook)
    assert raw == GOOD
    call = client.messages.calls[0]
    assert call["model"] == MODEL == "claude-opus-5-5"
    assert call["output_format"] is RawReview
    content = call["messages"][0]["content"]
    assert "<contract>" in content and TEXT in content and "liability_cap" in content
    assert "thinking" not in call  # Opus 5.5 always thinks; depth is set with effort
    assert call["output_config"] == {"effort": "medium"}


@pytest.mark.parametrize("stop_reason,match", [("refusal", "declined"), ("max_tokens", "truncated")])
def test_claude_reviewer_bad_stop_reasons(playbook, stop_reason, match):
    client = fake_client(response=SimpleNamespace(stop_reason=stop_reason, parsed_output=None))
    with pytest.raises(ReviewError, match=match):
        ClaudeReviewer(client=client).raw_review("c1", TEXT, playbook)


def test_claude_reviewer_missing_parsed_output(playbook):
    client = fake_client(response=SimpleNamespace(stop_reason="end_turn", parsed_output=None))
    with pytest.raises(ReviewError, match="no structured output"):
        ClaudeReviewer(client=client).raw_review("c1", TEXT, playbook)


def test_claude_reviewer_wraps_api_errors(playbook):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    status_err = anthropic.RateLimitError("slow down", response=httpx.Response(429, request=req), body=None)
    with pytest.raises(ReviewError, match="429"):
        ClaudeReviewer(client=fake_client(error=status_err)).raw_review("c1", TEXT, playbook)
    conn_err = anthropic.APIConnectionError(request=req)
    with pytest.raises(ReviewError, match="network"):
        ClaudeReviewer(client=fake_client(error=conn_err)).raw_review("c1", TEXT, playbook)


def test_fixture_reviewer_missing_and_invalid(tmp_path, playbook):
    r = FixtureReviewer(tmp_path)
    with pytest.raises(ReviewError, match="no fixture"):
        r.raw_review("absent", TEXT, playbook)
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(ReviewError, match="invalid fixture"):
        r.raw_review("bad", TEXT, playbook)
    (tmp_path / "wrong.json").write_text(json.dumps({"findings": [{"clause_id": "x", "status": "maybe"}]}))
    with pytest.raises(ReviewError, match="invalid fixture"):
        r.raw_review("wrong", TEXT, playbook)


def test_review_contract_rejects_empty_text(playbook):
    with pytest.raises(ReviewError, match="empty"):
        review_contract(FixtureReviewer("."), "c1", "   \n", playbook)


def test_review_contract_end_to_end_with_fake_client(playbook):
    client = fake_client(response=SimpleNamespace(stop_reason="end_turn", parsed_output=GOOD))
    review = review_contract(ClaudeReviewer(client=client), "c1", TEXT, playbook)
    assert len(review.findings) == len(playbook.clauses)
    cap = review.findings[0]
    assert cap.verified and cap.citation.start == TEXT.index("aggregate")
    assert sum(not f.verified for f in review.findings) == 3  # the other clauses were not returned


def test_user_message_contains_every_clause(playbook):
    msg = build_user_message("text", playbook)
    for cid in playbook.clause_ids:
        assert f"id: {cid}" in msg


def test_playbook_rejects_duplicates_and_empty(tmp_path):
    p = tmp_path / "pb.json"
    clause = {"id": "a", "name": "A", "standard": "s", "high_risk_if": "h"}
    p.write_text(json.dumps({"clauses": [clause, clause]}))
    with pytest.raises(ValueError, match="unique"):
        load_playbook(p)
    p.write_text(json.dumps({"clauses": []}))
    with pytest.raises(ValueError, match="no clauses"):
        load_playbook(p)
