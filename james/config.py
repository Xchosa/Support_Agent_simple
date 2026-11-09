import ipaddress
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import Field, field_validator

from .schemas import StrictModel

CANONICAL_PRIORITIES = {
    "P1": "The platform or a business-critical report is down for many users.",
    "P2": "A report is wrong or outdated for a whole department.",
    "P3": "One person is affected, or a workaround exists.",
    "P4": "Question, wish or idea.",
}


class Settings(StrictModel):
    host: str = "http://localhost:11434"
    model: str = "deepseek-r1:1.5b"
    timeout: float = Field(default=60.0, gt=0, le=600)
    context_length: int = Field(default=4096, ge=2048, le=32768)
    max_tokens: int = Field(default=256, ge=64, le=2048)
    keep_alive: str = "5m"
    fallback: Literal["rules", "error"] = "rules"
    recurrence_policy: Literal["new_ticket", "link_existing"] = "new_ticket"
    priority_definitions: dict[str, str] = Field(
        default_factory=lambda: CANONICAL_PRIORITIES.copy()
    )
    priority_mapping: dict[str, Literal["P1", "P2", "P3", "P4"]] = Field(
        default_factory=lambda: {
            "widespread_outage": "P1",
            "department_data": "P2",
            "individual": "P3",
            "request": "P4",
        }
    )

    @field_validator("host")
    @classmethod
    def local_endpoint(cls, value):
        parsed = urlsplit(value)
        try:
            loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
        except ValueError:
            loopback = parsed.hostname in {"localhost", "ollama"}
        if (
            not loopback
            or parsed.scheme != "http"
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Ollama must use a local HTTP endpoint without credentials or path")
        return value.rstrip("/")

    @field_validator("model")
    @classmethod
    def local_model(cls, value):
        if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", value) or "cloud" in value.casefold():
            raise ValueError("Only local Ollama model names are supported")
        return value

    @field_validator("priority_mapping")
    @classmethod
    def complete_mapping(cls, value):
        if set(value) != {"widespread_outage", "department_data", "individual", "request"}:
            raise ValueError("Priority mapping requires all four impact categories")
        return value


def load_settings(env_file: Path, policy_file: Path | None = None, **overrides) -> Settings:
    # Interpolation disabled: environment-file values cannot expand unrelated process secrets.
    values = {**dotenv_values(env_file, interpolate=False), **os.environ}
    mapping = {
        "host": "OLLAMA_HOST",
        "model": "OLLAMA_GENERATION_MODEL",
        "timeout": "OLLAMA_TIMEOUT",
        "context_length": "OLLAMA_CONTEXT_LENGTH",
        "max_tokens": "OLLAMA_MAX_TOKENS",
        "keep_alive": "OLLAMA_KEEP_ALIVE",
    }
    kwargs = {key: values[name] for key, name in mapping.items() if values.get(name)}
    for key, cast in (("timeout", float), ("context_length", int), ("max_tokens", int)):
        if key in kwargs:
            kwargs[key] = cast(kwargs[key])
    if policy_file:
        import json

        kwargs.update(json.loads(policy_file.read_text(encoding="utf-8")))
    kwargs.update({key: value for key, value in overrides.items() if value is not None})
    return Settings.model_validate(kwargs)
