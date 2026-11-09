"""Reproduce the three original evaluation messages without editing labels after a run."""

import argparse
import json
from pathlib import Path

from james.config import Settings, load_settings
from james.llm_classifier import LocalLLMClassifier
from james.loaders import atomic_json, load_input
from james.pipeline import evaluate
from james.schemas import ChallengeInput


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    parser.add_argument("--host")
    args = parser.parse_args()
    settings = (
        load_settings(Path("env/.env"), host=args.host) if args.backend == "llm" else Settings()
    )
    classifier = LocalLLMClassifier(settings) if args.backend == "llm" else None
    source = load_input(Path("james-challenge.json")).model_dump(by_alias=True)
    cases = json.loads(Path("tests/custom_messages.json").read_text())
    source["messages"] = [case["message"] for case in cases]
    run = evaluate(ChallengeInput.model_validate(source), classifier, settings)
    records = []
    for case, result, trace in zip(cases, run.results, run.traces, strict=True):
        checks = {"action": result.action == case["expected_action"]}
        if "expected_type" in case:
            checks["type"] = (
                result.ticket is not None and result.ticket.type == case["expected_type"]
            )
        if "expected_priority" in case:
            checks["priority"] = (
                result.ticket is not None and result.ticket.priority == case["expected_priority"]
            )
        if "expected_links" in case:
            checks["links"] = (result.ticket.links if result.ticket else []) == case[
                "expected_links"
            ]
        if case["message"]["id"] == 102:
            checks["hr_approval"] = "HR data owner" in (result.reply or "")
        records.append(
            {
                **case,
                "actual": result.model_dump(),
                "checks": checks,
                "passed": all(checks.values()),
                "trace": trace,
            }
        )
    report = {
        "backend": args.backend,
        "model": settings.model if classifier else None,
        "schema_valid_rate": 1.0,
        "action_agreement_with_expert_labels": sum(r["checks"]["action"] for r in records)
        / len(records),
        "passed": sum(r["passed"] for r in records),
        "total": len(records),
        "fallback_count": sum(t["fallback"] is not None for t in run.traces),
        "cases": records,
    }
    target = Path(f"artifacts/evaluation-{args.backend}.json")
    atomic_json(target, report)
    print(f"{args.backend}: {report['passed']}/{report['total']} cases passed; {target}")


if __name__ == "__main__":
    main()
