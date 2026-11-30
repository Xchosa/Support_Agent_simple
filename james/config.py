import ipaddress
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import Field, field_validator

from .schemas import StrictModel

# Technical settings come from .env; the policy defaults below are business rules.
MODEL_ENV = {
    "host": "OLLAMA_HOST",
    "model": "OLLAMA_GENERATION_MODEL",
    "timeout": "OLLAMA_TIMEOUT",
    "context_length": "OLLAMA_CONTEXT_LENGTH",
    "max_tokens": "OLLAMA_MAX_TOKENS",
    "keep_alive": "OLLAMA_KEEP_ALIVE",
}
POLICY_ENV = {
    "fallback": "JAMES_FALLBACK",
    "recurrence_policy": "JAMES_RECURRENCE_POLICY",
}


class Settings(StrictModel):
    # Empty in rule mode. load_settings requires all six values in LLM mode.
    host: str | None = None
    model: str | None = None
    timeout: float | None = Field(default=None, gt=0, le=600)
    context_length: int | None = Field(default=None, ge=2048, le=32768)
    max_tokens: int | None = Field(default=None, ge=64, le=2048)
    keep_alive: str | None = Field(default=None, min_length=1)
    fallback: Literal["rules", "error"] = "rules"
    recurrence_policy: Literal["new_ticket", "link_existing"] = "new_ticket"

    @field_validator("host")
    @classmethod
    def local_endpoint(cls, value):
        if value is None:
            return value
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
        if value is None:
            return value
        if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", value) or "cloud" in value.casefold():
            raise ValueError("Only local Ollama model names are supported")
        return value


def load_settings(
    env_file: Path,
    backend: Literal["rules", "llm"] = "llm",
    *,
    host: str | None = None,
) -> Settings:
    # Interpolation disabled: environment-file values cannot expand unrelated process secrets.
    values = {**dotenv_values(env_file, interpolate=False), **os.environ}
    mapping = POLICY_ENV if backend == "rules" else MODEL_ENV | POLICY_ENV
    kwargs = {key: values[name] for key, name in mapping.items() if values.get(name)}
    if backend == "llm":
        if host is not None:
            kwargs["host"] = host  # The container binds its own local Ollama port.
        missing = [name for key, name in MODEL_ENV.items() if not kwargs.get(key)]
        if missing:
            raise ValueError("Missing LLM settings in .env: " + ", ".join(missing))
    for key, cast in (("timeout", float), ("context_length", int), ("max_tokens", int)):
        if key in kwargs:
            kwargs[key] = cast(kwargs[key])
    return Settings.model_validate(kwargs)
