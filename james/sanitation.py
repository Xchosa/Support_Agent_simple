import re

MARKER = "[REDACTED_SECRET]"
SECRET_FIELDS = {
    "password",
    "passwort",
    "passwd",
    "pwd",
    "apikey",
    "secret",
    "token",
    "accesstoken",
    "secretkey",
    "authorization",
}
PATTERNS = [
    re.compile(
        r'(?i)"(?:password|passwort|passwd|pwd|api[_ -]?key|access[_ -]?token|token|'
        r'secret|secret[_ -]?key|authorization)"\s*:\s*"((?:\\.|[^"\\])*)(?:"|$)'
    ),
    re.compile(
        r"(?i)\b(?:password|passwort|passwd|pwd|api[_ -]?key|access[_ -]?token|token|secret)"
        r"\s*(?:is|ist|=|:)\s*[\"']?([^\s\"'<>;,]+)"
    ),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,})\b"),
    re.compile(r"\b(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"),
    re.compile(r"(?i)\bBearer\s+([A-Za-z0-9_.-]+)"),
]


def secret_field(key: str) -> bool:
    return key.casefold().replace("_", "").replace("-", "") in SECRET_FIELDS


class Redactor:
    def __init__(self, value):
        self.secrets: set[str] = set()
        self._collect(value)

    def _collect(self, value):
        if isinstance(value, str):
            for pattern in PATTERNS:
                for match in pattern.finditer(value):
                    secret = match.group(1)
                    if secret and secret != MARKER:
                        self.secrets.add(secret)
        elif isinstance(value, dict):
            for key, item in value.items():
                if secret_field(key) and isinstance(item, str) and len(item) > 3 and item != MARKER:
                    self.secrets.add(item)
                self._collect(key)
                self._collect(item)
        elif isinstance(value, list):
            for item in value:
                self._collect(item)

    def text(self, value: str) -> str:
        for secret in sorted(self.secrets, key=len, reverse=True):
            value = value.replace(secret, MARKER)
        for pattern in PATTERNS:
            value = pattern.sub(
                lambda m: (
                    m.group(0)[: m.start(1) - m.start()]
                    + MARKER
                    + m.group(0)[m.end(1) - m.start() :]
                ),
                value,
            )
        return value

    def clean(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {
                self.text(k): MARKER if secret_field(k) else self.clean(v) for k, v in value.items()
            }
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
