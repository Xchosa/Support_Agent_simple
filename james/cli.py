import argparse
import json
import sys
from pathlib import Path

from .config import load_settings
from .loaders import atomic_json, load_input
from .pipeline import evaluate


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="James: offline support decisions (simulated ITSM)"
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, help="Also save decisions to this JSON file")
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    parser.add_argument("--env-file", type=Path, default=Path("env/.env"))
    args = parser.parse_args(argv)
    try:
        protected = [args.input, args.env_file]
        writes = [path for path in (args.output, args.trace) if path is not None]
        if len({path.resolve() for path in writes}) != len(writes) or {
            p.resolve() for p in writes
        } & {p.resolve() for p in protected}:
            raise ValueError(
                "Output paths must differ from each other and all input/configuration paths"
            )
        data = load_input(args.input)
        settings = load_settings(args.env_file, backend=args.backend)
        classifier = None
        if args.backend == "llm":
            from .llm_classifier import LocalLLMClassifier

            classifier = LocalLLMClassifier(settings)
        run = evaluate(data, classifier, settings)
        decisions = [result.model_dump() for result in run.results]
        if args.trace:
            atomic_json(args.trace, run.traces)
        if args.output:
            atomic_json(args.output, decisions)
        fallbacks = sum(trace["fallback"] is not None for trace in run.traces)
        if fallbacks:
            print(f"James: rule fallbacks: {fallbacks}", file=sys.stderr)
        print(json.dumps(decisions, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        # Do not print Pydantic input_value or network exception content: either may include secrets.
        print(
            f"James: {type(exc).__name__}: input, configuration, local model or output failed; "
            "check the documented schema, paths and local Ollama settings.",
            file=sys.stderr,
        )
        return 2
