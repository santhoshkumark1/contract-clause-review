# contract-clause-review

Claude reviews supplier contracts against a clause playbook and returns structured findings: for each playbook clause, a status (`compliant` / `deviation` / `missing`), a risk level (`low` / `medium` / `high`), a citation to the exact source text with character offsets and section number, and a short explanation. An eval set with labelled expected findings measures how good the reviews are.

The playbook covers four clauses: **liability cap, termination, auto-renewal, payment terms** (`data/playbook.json`). All companies, people and contracts in this repository are fictional.

## The design decision that matters most: never trust the model's citations

The model is asked to copy a verbatim quote for every finding. The code does not take that quote on faith. `contract_review/citations.py` searches for it in the contract (ignoring differences in whitespace, case and curly quotes) and maps it back to exact character offsets in the original text. If the quote cannot be found, for example because the model paraphrased or invented it, the finding is marked **unverified** and the contract is sent to human review. Clauses the model skipped are filled in as unverified `missing / high` rather than silently dropped.

This splits the work cleanly. Claude does the judgement (does this clause meet the standard, and how risky is it?). Deterministic code does the checking (is the evidence really in the document?). A reviewer can click straight to the cited span, and a made-up citation is caught every time, without a second model call.

Other choices that follow from it:
- **Structured outputs** (`client.messages.parse` with a Pydantic schema) so the response is always schema-valid JSON. There's no regex parsing of prose.
- **The same interface for live and offline reviewers.** `ClaudeReviewer` calls the API. `FixtureReviewer` replays stored model output from `data/fixtures/`, so the demo, eval and tests run for anyone without an API key.
- **The contract is wrapped in `<contract>` tags** and the system prompt says it is data, not instructions. This reduces the risk from instructions hidden in an uploaded document.

## Architecture

```mermaid
flowchart LR
    A[Contract text] --> R
    P[Playbook JSON] --> R
    subgraph R[Reviewer]
        direction TB
        L[ClaudeReviewer<br/>claude-opus-5-5<br/>structured output] 
        F[FixtureReviewer<br/>offline replay]
    end
    R -->|RawReview: clause, status,<br/>risk, quote, explanation| V[Citation verifier<br/>locate quote in source,<br/>fill skipped clauses]
    V --> O[Review<br/>findings + offsets + verified flag]
    O --> H{High risk or<br/>unverified?}
    H -->|yes| HR[Human review queue]
    H -->|no| OK[Auto-accept]
    O --> S[Scorer<br/>vs eval/labels.json]
    S --> M[Status / risk / citation accuracy,<br/>high-risk recall, pass rate]
```

```
contract_review/
  models.py      Pydantic models: RawFinding (model output) -> Finding (verified)
  playbook.py    load and validate the clause playbook
  reviewer.py    ClaudeReviewer (API) and FixtureReviewer (offline), one interface
  citations.py   quote location, offset mapping, verification rules
  scoring.py     compare reviews with labelled expected findings
  cli.py         `review` and `eval` commands
data/contracts/  5 fictional supplier contracts
data/fixtures/   stored model outputs for offline mode
eval/labels.json expected status, risk and evidence span for 20 clause findings
tests/           pytest suite (29 tests; no network)
```

## How to run

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Demo (offline, no API key needed)
python -m contract_review review                       # all sample contracts
python -m contract_review review quillon_logistics     # one contract
python -m contract_review review halvorsen_fabrication --json

# Eval: score reviews against the labelled set (exit code 2 if below --threshold)
python -m contract_review eval

# Tests
python -m pytest -q
```

Live mode calls Claude (`claude-opus-5-5`) through the official `anthropic` SDK. The zero-argument client finds credentials on its own:

```bash
ant auth login        # or: export ANTHROPIC_API_KEY=...   (see .env.example)
python -m contract_review --mode live review data/contracts/ostrander_cleaning.txt
python -m contract_review --mode live eval
```

## Sample output

```
$ python -m contract_review review halvorsen_fabrication
== halvorsen_fabrication ==
- liability_cap  deviation  risk=medium
    cite (s.5.1, chars 892-1018): "Seller's aggregate liability shall not exceed the amounts paid by Buyer in the six (6) months immediately preceding the claim."
    why: A 6-month cap is below the 12-month standard but above the 3-month high-risk floor, and carve-outs are present.
- termination    deviation  risk=low   
    cite (s.4.1, chars 661-747): "Buyer may terminate this agreement for any reason on ninety (90) days' written notice."
    why: 90 days' notice is longer than the 60-day standard but no fee applies.
- auto_renewal   compliant  risk=low   
    cite (s.2, chars 378-442): "Any renewal requires a written amendment signed by both parties."
    why: Renewal requires mutual written agreement, which meets the standard.
- payment_terms  deviation  risk=medium
    cite (s.3.2, chars 509-584): "Buyer shall pay each correct invoice within thirty (30) days after receipt."
    why: Net 30 is shorter than the net 45 standard but not below the 15-day high-risk threshold.

```

Eval (offline):

```
$ python -m contract_review eval
...
ostrander_cleaning      payment_terms   ok     ok    MISS  NO
...
clauses scored      : 20
status accuracy     : 100%
risk accuracy       : 95%
citation accuracy   : 95%
high-risk recall    : 100%
full-clause pass    : 90%
```

**About the offline numbers.** The fixtures are hand-written examples of model output, not recorded API responses. Two errors were added on purpose so the scorer and verifier have something to catch: a risk level that is too low (Halvorsen termination) and a paraphrased quote that the verifier flags as unverified (Ostrander payment terms). The offline scores show that the eval works. They do not measure the model. Run `--mode live eval` to measure the model.

## Eval design

Each of the 20 labelled findings (5 contracts × 4 clauses) has an expected `status`, `risk` and an `evidence` substring from the contract (or `null` for a missing clause). The scorer checks each part on its own:

| Metric | Correct when |
|---|---|
| status accuracy | the status matches the label |
| risk accuracy | the risk matches the label |
| citation accuracy | the verified citation span overlaps the labelled evidence span (or there is no citation when the label is `missing`) |
| high-risk recall | for clauses labelled high risk, the reviewer also said high. This is the metric to protect, since a missed high-risk clause costs the most |
| full-clause pass | status, risk and citation all correct |

The contracts were written to cover the boundaries of the playbook: fully compliant (Brightmoor), everything high risk (Quillon), mid-range deviations (Halvorsen), a missing clause and a missing termination-for-convenience right (Ostrander), and a prepayment trap inside otherwise friendly terms (Vellacott).

## Production notes

**Deployment.** Wrap `review_contract` in a small HTTP service or a queue worker. Contracts arrive from the contract management system, and findings are written back as structured records. Keep the API key in a secret manager. The SDK's zero-argument client also picks up workload identity federation, so no key needs to live on the host. Contracts are confidential, so check data-retention terms and pin the inference region if required (`inference_geo`). PDF and DOCX inputs need a text-extraction step before review. Character offsets then refer to the extracted text, so store it alongside the original file.

**Monitoring.** Log the request id, latency, token usage and stop reason for every call. Track over time:
- the unverified-citation rate (an early sign of prompt or model drift)
- the share of contracts routed to human review
- how often reviewers overturn findings, which becomes new labelled data

Run `eval --mode live` in CI on prompt, playbook or model changes, and block merges on drops in high-risk recall.

**Next steps.**
- Enable server-side refusal fallbacks (`fallbacks`, beta) so a declined request is retried automatically.
- Cache the system prompt and playbook (`cache_control`) to cut costs on large batches.
- Use the Message Batches API for back-catalogue reviews at half the cost.
- Grow the eval set with real-world clause variants and use reviewer overturns as labels.
- Add redline suggestions: proposed replacement text that meets the playbook standard.
- Support multiple quotes per finding (for example, a cap and its carve-outs in different sections).

**Known limits.** The live path is covered by tests with a fake client. Live scores depend on the model and are not checked into the repo. Quote matching is exact after normalisation, so a quote with a single changed word counts as unverified. That is the intended trade-off: false alarms go to a human, and fabrications never pass.
