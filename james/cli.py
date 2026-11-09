import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .config import Settings, load_settings
from .loaders import atomic_json, load_input
from .pipeline import evaluate


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="James: offline support decisions (simulated ITSM)"
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, default=Path("actions.json"))
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    parser.add_argument("--env-file", type=Path, default=Path("env/.env"))
    parser.add_argument("--policy-file", type=Path)
    parser.add_argument("--host")
    parser.add_argument("--model")
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--fallback", choices=("rules", "error"))
    args = parser.parse_args(argv)
    try:
        protected = [args.input, args.env_file] + ([args.policy_file] if args.policy_file else [])
        writes = [args.output] + ([args.trace] if args.trace else [])
        if len({path.resolve() for path in writes}) != len(writes) or {
            p.resolve() for p in writes
        } & {p.resolve() for p in protected}:
            raise ValueError(
                "Output paths must differ from each other and all input/configuration paths"
            )
        data = load_input(args.input)
        settings = (
            load_settings(
                args.env_file,
                args.policy_file,
                host=args.host,
                model=args.model,
                timeout=args.timeout,
                fallback=args.fallback,
            )
            if args.backend == "llm"
            else Settings.model_validate(json.loads(args.policy_file.read_text(encoding="utf-8")))
            if args.policy_file
            else Settings()
        )
        classifier = None
        if args.backend == "llm":
            from .llm_classifier import LocalLLMClassifier

            classifier = LocalLLMClassifier(settings)
        run = evaluate(data, classifier, settings)
        if args.trace:
            atomic_json(args.trace, run.traces)
        atomic_json(args.output, [result.model_dump() for result in run.results])
        fallbacks = sum(trace["fallback"] is not None for trace in run.traces)
        print(f"Read {len(run.results)} messages; wrote {args.output}; rule fallbacks: {fallbacks}")
        return 0
    except (ValueError, ValidationError, OSError):
        # Do not print Pydantic input_value or network exception content: either may include secrets.
        print(
            "James: input, configuration, local model or output validation failed; "
            "check the documented schema, paths and local Ollama settings.",
            file=sys.stderr,
        )
        return 2
