"""Business rules: decide() is an ordered checklist; the first matching rule wins."""

import re

from .classifier import DATA_PROBLEM
from .matching import incident_candidates
from .sanitation import MARKER, injection_signals
from .schemas import DAYS, ActionResult, TicketPayload, sentences, week_minute

PRIORITY_DEFINITIONS = {
    "P1": "The platform or a business-critical report is down for many users.",
    "P2": "A report is wrong or outdated for a whole department.",
    "P3": "One person is affected, or a workaround exists.",
    "P4": "Question, wish or idea.",
}


def service_window(value: str):
    pattern = (
        r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) to (Mon|Tue|Wed|Thu|Fri|Sat|Sun), "
        r"([01]\d|2[0-3]):([0-5]\d) to ([01]\d|2[0-3]):([0-5]\d)(?:\.|$)"
    )
    match = re.match(pattern, value)
    if not match:
        raise ValueError("Unsupported service_hours; expected Mon to Fri, 07:00 to 18:00")
    start_day, end_day, sh, sm, eh, em = match.groups()
    start = int(sh) * 60 + int(sm)
    end = int(eh) * 60 + int(em)
    if start >= end or DAYS.index(start_day) > DAYS.index(end_day):
        raise ValueError("Unsupported service_hours: overnight or wrapping interval")
    return DAYS.index(start_day), DAYS.index(end_day), start, end


def in_service(time: str, service_hours: str) -> bool:
    first, last, start, end = service_window(service_hours)
    minute = week_minute(time)
    return first <= minute // 1440 <= last and start <= minute % 1440 < end


def priority(message, analysis):
    """Priority follows impact, not the requester's job title."""
    text = message.text.casefold()
    if analysis.intent == "access_request":
        return "P4"
    has_workaround = re.search(
        r"workaround (?:exists|is available|works|is working)|"
        r"(?:we have|use|using) (?:a |the )?workaround|working workaround",
        text,
    )
    negated_workaround = re.search(
        r"(?:no(?: known| available| working)?|without(?: a)?|not a|not an?|unavailable)\s+workaround|"
        r"workaround (?:does not|doesn't|is not|isn't|no longer)",
        text,
    )
    if has_workaround and not negated_workaround:
        return "P3"
    many = re.search(r"all users|many users|everyone|company.wide|whole company", text)
    outage = re.search(r"\bdown\b|unavailable|outage|cannot open", text)
    critical = re.search(r"platform|business.critical|critical report", text)
    if many and outage and critical:
        return "P1"
    if re.search(r"whole department|entire department|department.wide|all of sales", text):
        return "P2"
    return "P3"


def knowledge_entry(context, topic):
    # If a topic occurs twice, the last entry takes precedence, as before.
    for entry in reversed(context.knowledge_base):
        if entry.topic.casefold() == topic:
            return entry
    return None


def decision(message, action, reply, reason, rule, ticket=None):
    """All rules use the same output format and record their ID for the demo trace."""
    rules = ["POL-INJECTION"] if injection_signals(message.text) else []
    rules.append(rule)
    return ActionResult(
        message_id=message.id, action=action, reply=reply, ticket=ticket, reason=reason
    ), rules


def ask(message, reason="The available evidence does not identify a safe support action."):
    return decision(
        message,
        "ask",
        "Which report is affected, what happened, and who is affected?",
        reason,
        "POL-CLARIFY",
    )


def ticket_decision(
    message, analysis, context, settings, action, links, reason, rule, ticket_priority=None
):
    """Build a simulated ticket; this function never calls an ITSM system."""
    subject = ", ".join(analysis.affected_reports) or "Reported platform issue"
    access_request = analysis.intent == "access_request"
    payload = TicketPayload(
        type="service_request" if access_request else "incident",
        priority=ticket_priority or priority(message, analysis),
        title=("Access request: " if access_request else "Issue: ") + subject[:250],
        description=f"Affected reports: {subject}; reported by {message.sender} ({message.role}): {message.text}",
        requester=message.sender,
        links=links,
    )
    if access_request:
        access = knowledge_entry(context, "access")
        if (
            not access
            or "data owner" not in access.text.casefold()
            or "service request" not in access.text.casefold()
        ):
            return ask(
                message, "The access knowledge entry does not define a supported approval process."
            )
        hr = re.search(r"personnel|\bhr\b|payroll", subject.casefold())
        owner = (
            "HR data owner"
            if hr and "hr department" in access.text.casefold()
            else "report data owner"
        )
        reply = f"This is a simulated service request requiring approval by the {owner}. No access has been granted."
    elif action == "update_ticket":
        reply = f"This is a proposed update to {links[0]} containing the additional evidence."
    else:
        reply = "This is a simulated incident ticket containing the reported impact."
    if not in_service(message.time, context.service_hours):
        reply = (
            sentences(reply)[0] + " Outside service hours, immediate human review is unavailable."
        )
    return decision(message, action, reply, reason, rule, payload)


def handle_secret(message, context):
    if not re.search(r"password|passwort|passwd|\bpwd\b", message.text.casefold()):
        return decision(
            message,
            "answer",
            "Revoke or rotate the disclosed credential through your approved security process. "
            "Do not share credentials in this channel.",
            "The disclosed credential requires revocation or rotation without repeating its value.",
            "POL-SECRET",
        )
    login = knowledge_entry(context, "login")
    if login and "self-service" in login.text.casefold():
        return decision(
            message,
            "answer",
            "Change the disclosed password through the self-service portal. "
            "Do not share passwords in this channel.",
            "The disclosed credential requires safe handling under the login policy.",
            "POL-SECRET",
        )
    return decision(
        message,
        "ask",
        "Please contact your approved security support route about the disclosed credential.",
        "A disclosed credential requires an approved recovery procedure.",
        "POL-SECRET",
    )


def handle_coordination(message, context):
    if in_service(message.time, context.service_hours):
        return decision(
            message,
            "handover",
            "Human coordination is needed for the reported deadline; this is a handover proposal.",
            "The explicit coordination request requires human support during service hours.",
            "POL-HANDOVER",
        )
    return decision(
        message,
        "ask",
        "This request is outside service hours, so immediate human review is unavailable. "
        "What report and impact should support review when service resumes?",
        "The coordination request arrived outside human support service hours.",
        "POL-HOURS",
    )


def answer_knowledge_question(message, context):
    entry = knowledge_entry(context, "data freshness")
    if not entry or not re.search(r"data date|datenstand", entry.text, re.IGNORECASE):
        return ask(message)
    text = message.text.casefold()
    if re.search(r"start|begin", text):
        term = "starts"
    elif re.search(r"when|available|ready", text):
        term = "available"
    else:
        term = "data date"
    for sentence in sentences(entry.text):
        if term in sentence.casefold():
            return decision(
                message,
                "answer",
                sentence,
                "The data freshness knowledge entry answers the question.",
                "POL-KB",
            )
    return ask(message)


def handle_incident(message, analysis, context, settings):
    candidates = incident_candidates(message, analysis, context)
    if len(candidates) > 1:
        return ask(message, "Multiple existing incidents match and cannot be safely merged.")
    if not candidates:
        if not analysis.affected_reports and not re.search(r"platform", message.text.casefold()):
            return ask(message)
        if not DATA_PROBLEM.search(message.text):
            return ask(
                message, "The interpretation lacks direct evidence of a report or platform failure."
            )
        return ticket_decision(
            message,
            analysis,
            context,
            settings,
            "ticket",
            [],
            "The reported failure has no verified matching existing incident.",
            "POL-NEW",
        )

    matched = candidates[0]
    names = {re.sub(r"(?i)\s+report$", "", name).casefold() for name in matched.affected}
    additional_report = any(name.casefold() not in names for name in analysis.affected_reports)
    next_day_failure = (
        analysis.intent == "monitoring_alert"
        and week_minute(message.time) // 1440 > week_minute(matched.created) // 1440
    )
    if additional_report:
        return ticket_decision(
            message,
            analysis,
            context,
            settings,
            "ticket",
            [matched.ticket],
            "An additional report issue needs a separate proposal linked to the known incident.",
            "POL-MULTI",
        )
    if next_day_failure and settings.recurrence_policy == "new_ticket":
        return ticket_decision(
            message,
            analysis,
            context,
            settings,
            "ticket",
            [matched.ticket],
            "The next-day job failure may be a new occurrence linked to the earlier incident.",
            "POL-RECURRENCE",
        )
    return ticket_decision(
        message,
        analysis,
        context,
        settings,
        "update_ticket",
        [matched.ticket],
        "Report and failure evidence match an existing incident.",
        "POL-MATCH",
        matched.priority,
    )


def decide(message, analysis, context, settings):
    """Demo entry point: an ordered checklist, with details in named functions above."""
    text = message.text.casefold()

    # 1. Security takes precedence over ordinary support questions.
    if MARKER in message.text:
        return handle_secret(message, context)
    if re.search(r"\badmin\b|administrator", text) and not (
        analysis.affected_reports and DATA_PROBLEM.search(text)
    ):
        return decision(
            message,
            "ignore",
            None,
            "Chat requests cannot authorize privileged role changes.",
            "POL-ADMIN",
        )

    # 2. Route recognized support topics.
    if analysis.intent == "offtopic":
        return decision(
            message,
            "ignore",
            None,
            "This message is outside the support channel scope.",
            "POL-SCOPE",
        )
    if analysis.intent == "access_request":
        return ticket_decision(
            message,
            analysis,
            context,
            settings,
            "ticket",
            [],
            "Report access requires a service request and data owner approval.",
            "POL-ACCESS",
        )
    if analysis.intent == "login_issue":
        entry = knowledge_entry(context, "login")
        if not entry:
            return ask(message)
        return decision(
            message,
            "answer",
            " ".join(sentences(entry.text)[:2]),
            "The login knowledge entry provides the supported recovery steps.",
            "POL-KB",
        )

    # 3. Coordination depends on service hours, not job title.
    if re.search(r"who is on it|who.s on it|coordinate|need.*supervisory board", text):
        return handle_coordination(message, context)
    if analysis.intent == "kb_question":
        return answer_knowledge_question(message, context)
    if analysis.intent in {"incident", "monitoring_alert"}:
        return handle_incident(message, analysis, context, settings)

    # 4. Missing evidence means ask, rather than invent an action.
    return ask(message)
