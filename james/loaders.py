import json
import os
import tempfile
from pathlib import Path

from .schemas import ChallengeInput


def load_input(path: Path) -> ChallengeInput:
    if path.suffix.lower() != ".json":
        raise ValueError("Input must be a JSON file")
    if path.stat().st_size > 5_000_000:
        raise ValueError("Input exceeds 5 MB")
    text = path.read_text(encoding="utf-8")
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
