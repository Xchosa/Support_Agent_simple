import re

from .classifier import DATA_PROBLEM
from .schemas import week_minute


def incident_candidates(message, analysis, context):
    """Conservative name + symptom matching; future incidents cannot explain past messages."""

    text = message.text.casefold()
    if not DATA_PROBLEM.search(text):
        return []
    if re.search(r"access denied|permissions?|not authorized", text):
        return []
    names = {re.sub(r"(?i)\s+report$", "", name).casefold() for name in analysis.affected_reports}
    candidates = []
    for incident in context.known_incidents:
        if week_minute(incident.created) > week_minute(message.time):
            continue
        if re.search(r"(?i)\b(?:resolved|closed)\b", incident.status):
            continue
        affected = {re.sub(r"(?i)\s+report$", "", name).casefold() for name in incident.affected}
        # A common data-run failure is distinct from a display/access outage.
        data_symptom = bool(
            re.search(
                r"stale|outdated|missing|friday|yesterday|wrong data|"
                r"not updated|figures are from",
                text,
            )
        ) or bool(re.search(r"(?:nightly run|data refresh|pipeline|ingestion).*fail", text))
        known_data = bool(
            re.search(r"(?i)run.*fail|stale|outdated|data", incident.title + incident.status)
        )
        if names & affected and data_symptom and known_data:
            candidates.append(incident)
    return candidates
