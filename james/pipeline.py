import time
from dataclasses import dataclass

from .classifier import RuleBasedClassifier
from .config import Settings
from .policies import decide, service_window
from .sanitation import Redactor
from .schemas import ActionResult, ChallengeInput, MessageAnalysis, week_minute


@dataclass
class RunResult:
    results: list[ActionResult]
    traces: list[dict]


def evaluate(data: ChallengeInput, classifier=None, settings: Settings | None = None) -> RunResult:
    settings = settings or Settings()
    if data.context.priorities != settings.priority_definitions:
        raise ValueError(
            "Unsupported priority definitions; provide an explicit matching policy configuration"
        )
    service_window(data.context.service_hours)
    raw = data.model_dump(by_alias=True)
    redactor = Redactor(raw)
    safe = ChallengeInput.model_validate(redactor.clean(raw))
    baseline = RuleBasedClassifier()
    results = {}
    traces = {}
    history = []
    known_ids = {incident.ticket for incident in safe.context.known_incidents}
    for message in sorted(safe.messages, key=lambda item: week_minute(item.time)):
        started = time.perf_counter()
        fallback = None
        analysis = baseline.analyze(message, safe.context, history)
        backend = "rules"
        if classifier is not None:
            try:
                suggestion = classifier.analyze(message, safe.context, history)
                suggestion = MessageAnalysis.model_validate(suggestion.model_dump())
                # Security, access, and clearly recognized intents are guarded by deterministic rules.
                if analysis.intent == "unknown":
                    analysis = suggestion
                else:
                    allowed = (
                        message.text + " " + " ".join(m.text for m in history[-2:])
                    ).casefold()
                    analysis.affected_reports = list(
                        dict.fromkeys(
                            analysis.affected_reports
                            + [
                                report
                                for report in suggestion.affected_reports
                                if report.casefold() in allowed
                            ]
                        )
                    )
                backend = "llm"
            except (ValueError, OSError, TimeoutError) as exc:
                # Never log exception strings: providers can include raw request/response data.
                if settings.fallback == "error":
                    raise ValueError("Local classifier failed; no output exported") from None
                fallback = type(exc).__name__
        result, policies = decide(message, analysis, safe.context, settings)
        result = ActionResult.model_validate(redactor.clean(result.model_dump()))
        if result.ticket and not set(result.ticket.links) <= known_ids:
            raise ValueError("Output contains an unverified incident reference")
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
