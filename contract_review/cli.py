"""Command-line entry points: review contracts and run the eval."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .citations import section_of
from .models import Review
from .playbook import DEFAULT_PLAYBOOK, load_playbook
from .reviewer import ClaudeReviewer, FixtureReviewer, ReviewError, review_contract
from .scoring import build_report, score_review

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "data" / "contracts"
FIXTURES = ROOT / "data" / "fixtures"
LABELS = ROOT / "eval" / "labels.json"


def make_reviewer(mode: str, fixture_dir: Path = FIXTURES):
    if mode == "offline":
        return FixtureReviewer(fixture_dir)
    if mode == "live":
        return ClaudeReviewer()
    raise ValueError(f"unknown mode {mode!r}")


def format_review(review: Review, source: str) -> str:
    lines = [f"== {review.contract_id} =="]
    for f in review.findings:
        flag = "" if f.verified else "  [UNVERIFIED: " + "; ".join(f.issues) + "]"
        lines.append(f"- {f.clause_id:<14} {f.status.value:<10} risk={f.risk.value:<6}{flag}")
        if f.citation:
            sec = section_of(source, f.citation.start)
            where = f"s.{sec}, " if sec else ""
            lines.append(f'    cite ({where}chars {f.citation.start}-{f.citation.end}): "{f.citation.quote}"')
        lines.append(f"    why: {f.explanation}")
    if review.needs_human_review:
        lines.append("  -> route to human review (high risk or unverified citation)")
    return "\n".join(lines)


def _contract_paths(names: list[str]) -> list[Path]:
    if not names:
        return sorted(CONTRACTS.glob("*.txt"))
    return [Path(n) if Path(n).suffix else CONTRACTS / f"{n}.txt" for n in names]


def cmd_review(args) -> int:
    playbook = load_playbook(args.playbook)
    reviewer = make_reviewer(args.mode)
    out = []
    code = 0
    for path in _contract_paths(args.contracts):
        if not path.exists():
            print(f"error: contract not found: {path}", file=sys.stderr)
            code = 1
            continue
        text = path.read_text(encoding="utf-8")
        try:
            review = review_contract(reviewer, path.stem, text, playbook)
        except ReviewError as e:
            print(f"error: {e}", file=sys.stderr)
            code = 1
            continue
        out.append(review.model_dump(mode="json"))
        if not args.json:
            print(format_review(review, text) + "\n")
    if args.json:
        print(json.dumps(out, indent=2))
    return code


def cmd_eval(args) -> int:
    playbook = load_playbook(args.playbook)
    reviewer = make_reviewer(args.mode)
    labels_by_contract = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    scores, reviews = [], {}
    for cid, labels in labels_by_contract.items():
        text = (CONTRACTS / f"{cid}.txt").read_text(encoding="utf-8")
        try:
            review = review_contract(reviewer, cid, text, playbook)
        except ReviewError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        reviews[cid] = review
        scores.extend(score_review(review, labels, text))
    report = build_report(scores, labels_by_contract, reviews)

    print(f"{'contract':<24}{'clause':<16}status risk  cite  verified")
    for s in report.scores:
        mark = lambda ok: "ok  " if ok else "MISS"
        print(f"{s.contract_id:<24}{s.clause_id:<16}{mark(s.status_ok)}   {mark(s.risk_ok)}  "
              f"{mark(s.citation_ok)}  {'yes' if s.verified else 'NO'}")
    print()
    print(f"clauses scored      : {len(report.scores)}")
    print(f"status accuracy     : {report.status_accuracy:.0%}")
    print(f"risk accuracy       : {report.risk_accuracy:.0%}")
    print(f"citation accuracy   : {report.citation_accuracy:.0%}")
    print(f"high-risk recall    : {report.high_risk_recall:.0%}")
    print(f"full-clause pass    : {report.pass_rate:.0%}")
    if report.pass_rate < args.threshold:
        print(f"FAIL: pass rate below threshold {args.threshold:.0%}")
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="contract-review", description=__doc__)
    p.add_argument("--mode", choices=["offline", "live"], default="offline",
                   help="offline replays fixtures (no API key); live calls Claude")
    p.add_argument("--playbook", type=Path, default=DEFAULT_PLAYBOOK)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("review", help="review contracts against the playbook")
    r.add_argument("contracts", nargs="*", help="contract ids or paths (default: all sample contracts)")
    r.add_argument("--json", action="store_true", help="print JSON instead of text")
    r.set_defaults(func=cmd_review)

    e = sub.add_parser("eval", help="score reviews against labelled expected findings")
    e.add_argument("--labels", type=Path, default=LABELS)
    e.add_argument("--threshold", type=float, default=0.8, help="minimum full-clause pass rate")
    e.set_defaults(func=cmd_eval)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
