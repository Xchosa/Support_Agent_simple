import re
from typing import Protocol

from .schemas import ChallengeContext, IncomingMessage, MessageAnalysis

DATA_PROBLEM = re.compile(
    r"(?i)stale|outdated|wrong data|missing|shows? (?:last |Friday|yesterday)|"
    r"failed|failure|not updated|figures are from|down|unavailable|broken|"
    r"access denied|not loading|incorrect"
)
REFERENCE = re.compile(r"(?i)\bsame here\b|also happening|on my side|same problem")


def report_names(message: IncomingMessage, context: ChallengeContext) -> list[str]:
    text = message.text
    reports = []
    for incident in context.known_incidents:
        for name in incident.affected:
            alias = re.sub(r"(?i)\s+report$", "", name)
            if (
                re.search(r"(?i)(?<!\w)" + re.escape(alias) + r"(?!\w)", text)
                or alias.casefold() == "order intake"
                and re.search(r"(?i)order figures", text)
            ):
                reports.append(alias)
        if incident.ticket in text:
            reports.extend(re.sub(r"(?i)\s+report$", "", name) for name in incident.affected)
    for match in re.finditer(r"\b([A-Z][\w-]*(?:\s+[A-Z][\w-]*){0,4})\s+report\b", text):
        name = match.group(1)
        name = re.sub(r"^(?:The|My|Our|And|Please)\s+", "", name)
        if name.casefold() not in {"the", "a", "each", "every", "revenue report"}:
            reports.append(name)
    for match in re.finditer(
        r"(?i)\b(?:the|my|our)\s+([\w-]+(?:\s+[\w-]+){0,3}?)\s+report\b", text
    ):
        reports.append(match.group(1))
    return list({name.casefold(): name for name in reports}.values())


class Classifier(Protocol):
    def analyze(
        self, message: IncomingMessage, context: ChallengeContext, history: list[IncomingMessage]
    ) -> MessageAnalysis: ...


class RuleBasedClassifier:
    def analyze(self, message, context, history):
        text = message.text.casefold()
        reports = report_names(message, context)
        if REFERENCE.search(text) and history:
            reports = list(dict.fromkeys(report_names(history[-1], context) + reports))
        if re.search(r"can.?t log in|cannot log in|login|log in|password|passwort", text):
            intent = "login_issue"
        elif (
            reports
            and DATA_PROBLEM.search(text)
            and "[alert]" not in text
            and "nightly run" not in text
        ):
            intent = "incident"
        elif re.search(
            r"(?:give|grant|need|request|want|enable).*access|access to|admin role", text
        ):
            intent = "access_request"
        elif "[alert]" in text or ("nightly run" in text and "failed" in text):
            intent = "monitoring_alert"
        elif DATA_PROBLEM.search(text):
            intent = "incident"
        elif re.search(r"data date|data freshness|when.*(?:data|run)|nightly.*start", text):
            intent = "kb_question"
        elif re.search(r"cake|lunch|coffee|football|🍰", text):
            intent = "offtopic"
        else:
            intent = "unknown"
        return MessageAnalysis(
            intent=intent, affected_reports=reports, evidence=message.text[:1000]
        )
