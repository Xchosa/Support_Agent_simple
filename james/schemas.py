import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Priority = Literal["P1", "P2", "P3", "P4"]
Action = Literal["answer", "ask", "ticket", "update_ticket", "handover", "ignore"]
Intent = Literal[
    "incident",
    "login_issue",
    "access_request",
    "kb_question",
    "monitoring_alert",
    "offtopic",
    "unknown",
]
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TIME_PATTERN = r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([01]\d|2[0-3]):([0-5]\d)"


def week_minute(value: str) -> int:
    match = re.fullmatch(TIME_PATTERN, value)
    if not match:
        raise ValueError("Time must be a weekday and HH:MM, e.g. Mon 07:12")
    day, hour, minute = match.groups()
    return DAYS.index(day) * 1440 + int(hour) * 60 + int(minute)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class IncomingMessage(StrictModel):
    id: int
    time: str
    sender: str = Field(alias="from", min_length=1, max_length=500)
    role: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=20000)

    @field_validator("time")
    @classmethod
    def valid_time(cls, value):
        week_minute(value)
        return value


class KnownIncident(StrictModel):
    ticket: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*-\d+$")
    priority: Priority
    created: str
    title: str = Field(min_length=1)
    affected: list[str] = Field(min_length=1)
    status: str

    @field_validator("created")
    @classmethod
    def valid_time(cls, value):
        week_minute(value)
        return value


class KnowledgeEntry(StrictModel):
    id: str
    topic: str
    text: str = Field(min_length=1)


class ChallengeContext(StrictModel):
    company: str
    platform: str
    channel: str
    bot: str
    service_hours: str
    priorities: dict[Priority, str]
    known_incidents: list[KnownIncident]
    knowledge_base: list[KnowledgeEntry]
    actions: dict[Action, str]
    output_schema: dict

    @model_validator(mode="after")
    def unique_references(self) -> Self:
        for items, attr in ((self.known_incidents, "ticket"), (self.knowledge_base, "id")):
            keys = [getattr(item, attr) for item in items]
            if len(set(keys)) != len(keys):
                raise ValueError("Duplicate context reference")
        if set(self.priorities) != {"P1", "P2", "P3", "P4"}:
            raise ValueError("Exactly four priorities are required")
        if set(self.actions) != {"answer", "ask", "ticket", "update_ticket", "handover", "ignore"}:
            raise ValueError("Exactly six actions are required")
        return self


class ChallengeInput(StrictModel):
    challenge: str
    note: str | None = None
    context: ChallengeContext
    messages: list[IncomingMessage]

    @model_validator(mode="after")
    def unique_messages(self) -> Self:
        ids = [m.id for m in self.messages]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate message IDs")
        return self


class MessageAnalysis(StrictModel):
    # Short schema deliberately suitable for small local models.
    intent: Intent
    affected_reports: list[str] = Field(default_factory=list, max_length=8)
    evidence: str = Field(default="", max_length=1000)


class TicketPayload(StrictModel):
    type: Literal["incident", "service_request"]
    priority: Priority
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=30000)
    requester: str = Field(min_length=1, max_length=500)
    links: list[str]


def sentences(text: str) -> list[str]:
    # Sentence punctuation followed by whitespace/end; decimals and IDs stay intact.
    return [s for s in re.split(r"(?<=[.!?])(?:\s+|$)", text.strip()) if s]


class ActionResult(StrictModel):
    message_id: int
    action: Action
    reply: str | None
    ticket: TicketPayload | None
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def action_contract(self) -> Self:
        if (self.action in {"ticket", "update_ticket"}) != (self.ticket is not None):
            raise ValueError("Ticket payload is required only for ticket actions")
        if self.action == "ignore" and self.reply is not None:
            raise ValueError("Ignore cannot have a reply")
        if self.action != "ignore" and not self.reply:
            raise ValueError("Action requires a reply")
        if self.reply and len(sentences(self.reply)) > 2:
            raise ValueError("Reply exceeds two sentences")
        if len(sentences(self.reason)) != 1:
            raise ValueError("Reason must be one sentence")
        if self.action == "update_ticket" and not self.ticket.links:
            raise ValueError("Update requires an existing ticket reference")
        return self
