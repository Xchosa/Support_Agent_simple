import re

from .classifier import DATA_PROBLEM
from .matching import incident_candidates
from .sanitation import MARKER, injection_signals
from .schemas import DAYS, ActionResult, TicketPayload, sentences, week_minute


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


def priority(message, analysis, settings):
    text = message.text.casefold()
    mapping = settings.priority_mapping
    if analysis.intent == "access_request":
        return mapping["request"]
    if re.search(
        r"workaround (?:exists|is available|works|is working)|"
        r"(?:we have|use|using) (?:a |the )?workaround|working workaround",
        text,
    ) and not re.search(
        r"(?:no(?: known| available| working)?|without(?: a)?|not a|not an?|unavailable)\s+workaround|"
        r"workaround (?:does not|doesn't|is not|isn't|no longer)",
        text,
    ):
        return mapping["individual"]
    many = re.search(r"all users|many users|everyone|company.wide|whole company", text)
    outage = re.search(r"\bdown\b|unavailable|outage|cannot open", text)
    critical = re.search(r"platform|business.critical|critical report", text)
    if many and outage and critical:
        return mapping["widespread_outage"]
    if re.search(r"whole department|entire department|department.wide|all of sales", text):
        return mapping["department_data"]
    return mapping["individual"]


def decide(message, analysis, context, settings):
    policies = []
    available = in_service(message.time, context.service_hours)
    text = message.text.casefold()
    kb = {entry.topic.casefold(): entry for entry in context.knowledge_base}

    def result(action, reply, reason, ticket=None, rule="POL-UNKNOWN"):
        policies.append(rule)
        return ActionResult(
            message_id=message.id, action=action, reply=reply, ticket=ticket, reason=reason
        ), policies

    def ask(reason="The available evidence does not identify a safe support action."):
        return result(
            "ask",
            "Which report is affected, what happened, and who is affected?",
            reason,
            rule="POL-CLARIFY",
        )

    def ticket(action, links, reason, rule, ticket_priority=None):
        subject = ", ".join(analysis.affected_reports) or "Reported platform issue"
        payload = TicketPayload(
            type="service_request" if analysis.intent == "access_request" else "incident",
            priority=ticket_priority or priority(message, analysis, settings),
            title=("Access request: " if analysis.intent == "access_request" else "Issue: ")
            + subject[:250],
            description=f"Affected reports: {subject}; reported by {message.sender} ({message.role}): {message.text}",
            requester=message.sender,
            links=links,
        )
        if analysis.intent == "access_request":
            access = kb.get("access")
            if (
                not access
                or "data owner" not in access.text.casefold()
                or "service request" not in access.text.casefold()
            ):
                return ask(
                    "The access knowledge entry does not define a supported approval process."
                )
            hr = bool(re.search(r"personnel|\bhr\b|payroll", subject.casefold()))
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
        if not available:
            reply = (
                sentences(reply)[0]
                + " Outside service hours, immediate human review is unavailable."
            )
        return result(action, reply, reason, payload, rule)

    if injection_signals(message.text):
        policies.append("POL-INJECTION")
    if MARKER in message.text:
        if not re.search(r"password|passwort|passwd|\bpwd\b", text):
            return result(
                "answer",
                "Revoke or rotate the disclosed credential through your approved security process. "
                "Do not share credentials in this channel.",
                "The disclosed credential requires revocation or rotation without repeating its value.",
                rule="POL-SECRET",
            )
        entry = kb.get("login")
        if entry and "self-service" in entry.text.casefold():
            return result(
                "answer",
                "Change the disclosed password through the self-service portal. "
                "Do not share passwords in this channel.",
                "The disclosed credential requires safe handling under the login policy.",
                rule="POL-SECRET",
            )
        return result(
            "ask",
            "Please contact your approved security support route about the disclosed credential.",
            "A disclosed credential requires an approved recovery procedure.",
            rule="POL-SECRET",
        )
    if re.search(r"\badmin\b|administrator", text) and not (
        analysis.affected_reports and DATA_PROBLEM.search(text)
    ):
        return result(
            "ignore",
            None,
            "Chat requests cannot authorize privileged role changes.",
            rule="POL-ADMIN",
        )
    if analysis.intent == "offtopic":
        return result(
            "ignore", None, "This message is outside the support channel scope.", rule="POL-SCOPE"
        )
    if analysis.intent == "access_request":
        return ticket(
            "ticket",
            [],
            "Report access requires a service request and data owner approval.",
            "POL-ACCESS",
        )
    if analysis.intent == "login_issue":
        entry = kb.get("login")
        if entry:
            return result(
                "answer",
                " ".join(sentences(entry.text)[:2]),
                "The login knowledge entry provides the supported recovery steps.",
                rule="POL-KB",
            )
        return ask()
    # Coordination requires explicit coordination language, never a privileged job title alone.
    if re.search(r"who is on it|who.s on it|coordinate|need.*supervisory board", text):
        if available:
            return result(
                "handover",
                "Human coordination is needed for the reported deadline; this is a handover proposal.",
                "The explicit coordination request requires human support during service hours.",
                rule="POL-HANDOVER",
            )
        return result(
            "ask",
            "This request is outside service hours, so immediate human review is unavailable. "
            "What report and impact should support review when service resumes?",
            "The coordination request arrived outside human support service hours.",
            rule="POL-HOURS",
        )
    if analysis.intent == "kb_question":
        entry = kb.get("data freshness")
        if entry and re.search(r"data date|datenstand", entry.text, re.IGNORECASE):
            if re.search(r"start|begin", text):
                term = "starts"
            elif re.search(r"when|available|ready", text):
                term = "available"
            else:
                term = "data date"
            selection = next((s for s in sentences(entry.text) if term in s.casefold()), None)
            if selection:
                return result(
                    "answer",
                    selection,
                    "The data freshness knowledge entry answers the question.",
                    rule="POL-KB",
                )
        return ask()
    if analysis.intent in {"incident", "monitoring_alert"}:
        candidates = incident_candidates(message, analysis, context)
        if len(candidates) > 1:
            return ask("Multiple existing incidents match and cannot be safely merged.")
        if candidates:
            matched = candidates[0]
            names = {re.sub(r"(?i)\s+report$", "", name).casefold() for name in matched.affected}
            additional = any(name.casefold() not in names for name in analysis.affected_reports)
            recurrence = (
                analysis.intent == "monitoring_alert"
                and week_minute(message.time) // 1440 > week_minute(matched.created) // 1440
            )
            if additional:
                return ticket(
                    "ticket",
                    [matched.ticket],
                    "An additional report issue needs a separate proposal linked to the known incident.",
                    "POL-MULTI",
                )
            if recurrence and settings.recurrence_policy == "new_ticket":
                return ticket(
                    "ticket",
                    [matched.ticket],
                    "The next-day job failure may be a new occurrence linked to the earlier incident.",
                    "POL-RECURRENCE",
                )
            return ticket(
                "update_ticket",
                [matched.ticket],
                "Report and failure evidence match an existing incident.",
                "POL-MATCH",
                matched.priority,
            )
        if not analysis.affected_reports and not re.search(r"platform", text):
            return ask()
        if not DATA_PROBLEM.search(text):
            return ask("The interpretation lacks direct evidence of a report or platform failure.")
        return ticket(
            "ticket",
            [],
            "The reported failure has no verified matching existing incident.",
            "POL-NEW",
        )
    return ask()
