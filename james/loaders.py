import json
import os
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from .schemas import ChallengeInput


class RawJSONParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.count = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.depth += 1
        elif dict(attrs).get("id") == "raw-json":
            self.count += 1
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.parts.append(data)


def load_input(path: Path) -> ChallengeInput:
    if path.stat().st_size > 5_000_000:
        raise ValueError("Input exceeds 5 MB")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".html", ".htm"}:
        parser = RawJSONParser()
        parser.feed(text)
        if parser.count != 1 or parser.depth:
            raise ValueError("HTML must contain exactly one complete #raw-json element")
        text = "".join(parser.parts)
    return ChallengeInput.model_validate(json.loads(text))


def atomic_json(path: Path, value) -> None:
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".james-", delete=False
        ) as stream:
            temp = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
