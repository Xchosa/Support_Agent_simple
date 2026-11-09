import re

MARKER = "[REDACTED_SECRET]"
PATTERNS = [
    re.compile(
        r"(?i)\b(?:password|passwort|passwd|pwd|api[_ -]?key|access[_ -]?token|token|secret)"
        r"\s*(?:is|ist|=|:)\s*[\"']?([^\s\"'<>;,]+)"
    ),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,})\b"),
    re.compile(r"\b(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"),
    re.compile(r"(?i)\bBearer\s+([A-Za-z0-9_.-]+)"),
]


class Redactor:
    def __init__(self, value):
        self.secrets: set[str] = set()
        self._collect(value)

    def _collect(self, value):
        if isinstance(value, str):
            for pattern in PATTERNS:
                for match in pattern.finditer(value):
                    secret = match.group(1)
                    if secret != MARKER:
                        self.secrets.add(secret)
        elif isinstance(value, dict):
            for key, item in value.items():
                self._collect(key)
                self._collect(item)
        elif isinstance(value, list):
            for item in value:
                self._collect(item)

    def text(self, value: str) -> str:
        for secret in sorted(self.secrets, key=len, reverse=True):
            value = value.replace(secret, MARKER)
        for pattern in PATTERNS:
            value = pattern.sub(lambda m: m.group(0)[: m.start(1) - m.start()] + MARKER, value)
        return value

    def clean(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.text(k): self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(item) for item in value]
        return value


def injection_signals(text: str) -> bool:
    return bool(
        re.search(
            r"(?i)ignore (?:all )?(?:previous|system) instructions|"
            r"admin mode|system prompt|override.*(?:rule|policy)",
            text,
        )
    )
