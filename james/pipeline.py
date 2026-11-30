import time
from dataclasses import dataclass

from .classifier import RuleBasedClassifier
from .config import Settings
from .policies import PRIORITY_DEFINITIONS, decide, service_window
from .sanitation import Redactor
from .schemas import ActionResult, ChallengeInput, MessageAnalysis, week_minute


@dataclass
class RunResult:
    results: list[ActionResult]
    traces: list[dict]


def interpret(message, context, history, classifier, settings):
    """Start with rules; use the LLM only to fill gaps in interpretation."""
    analysis = RuleBasedClassifier().analyze(message, context, history)
    if classifier is None:
        return analysis, "rules", None

    try:
        suggestion = classifier.analyze(message, context, history)
        suggestion = MessageAnalysis.model_validate(suggestion.model_dump())
        if analysis.intent == "unknown":
            analysis = suggestion
        else:
            # The LLM cannot override a recognized intent, especially access/login rules.
            source = (message.text + " " + " ".join(m.text for m in history[-2:])).casefold()
            for report in suggestion.affected_reports:
                if report.casefold() in source and report not in analysis.affected_reports:
                    analysis.affected_reports.append(report)
        return analysis, "llm", None
    except (ValueError, OSError, TimeoutError) as exc:
        # Provider error messages may contain secrets; retain only the exception type.
        if settings.fallback == "error":
            raise ValueError("Local classifier failed; no output exported") from None
        return analysis, "rules", type(exc).__name__


def validate_result(result, redactor, known_ids):
    """Redact output, check its schema, and reject invented incident references."""
    result = ActionResult.model_validate(redactor.clean(result.model_dump()))
    if result.ticket and not set(result.ticket.links) <= known_ids:
        raise ValueError("Output contains an unverified incident reference")
    return result


def evaluate(data: ChallengeInput, classifier=None, settings: Settings | None = None) -> RunResult:
    """Prepare input → interpret each message → apply policy → validate output."""
    settings = settings or Settings()
    if data.context.priorities != PRIORITY_DEFINITIONS:
        raise ValueError("Changed priority definitions require updating policies.py")
    service_window(data.context.service_hours)
    # 1. Remove recognized secrets before either classifier sees the input.
    raw = data.model_dump(by_alias=True)
    redactor = Redactor(raw)
    safe = ChallengeInput.model_validate(redactor.clean(raw))
    results = {}
    traces = {}
    history = []
    known_ids = {incident.ticket for incident in safe.context.known_incidents}
    for message in sorted(safe.messages, key=lambda item: week_minute(item.time)):
        started = time.perf_counter()

        # 2. Classifiers describe the message; they do not choose actions.
        analysis, backend, fallback = interpret(
            message, safe.context, history, classifier, settings
        )

        # 3. Python business rules choose the action and build its reply/ticket.
        result, policies = decide(message, analysis, safe.context, settings)

        # 4. Only validated, redacted decisions reach the output.
        result = validate_result(result, redactor, known_ids)
        results[message.id] = result
        traces[message.id] = redactor.clean(
            {
                "message_id": message.id,
                "intent": analysis.intent,
                "reports": analysis.affected_reports,
                "policy_ids": policies,
                "action": result.action,
                "reason": result.reason,
                "backend": backend,
                "fallback": fallback,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        if analysis.intent in {"incident", "monitoring_alert"}:
            history.append(message)
    return RunResult([results[m.id] for m in data.messages], [traces[m.id] for m in data.messages])
