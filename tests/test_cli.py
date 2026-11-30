import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from james.cli import main
from james.loaders import load_input

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).resolve().parents[1] / "james-challenge.json"


def test_input_is_json_only():
    with pytest.raises(ValueError, match="JSON"):
        load_input(SOURCE.with_name("james-challenge-guide.html"))


def test_stdout_is_only_pretty_json_without_implicit_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main([str(SOURCE)]) == 0
    output = capsys.readouterr()
    decisions = json.loads(output.out)
    assert len(decisions) == 8
    assert output.out.startswith("[\n  {\n")
    assert "Summer2026!" not in output.out
    assert list(tmp_path.iterdir()) == []


def test_explicit_output_matches_stdout(tmp_path, capsys):
    target = tmp_path / "actions.json"
    assert main([str(SOURCE), "--output", str(target)]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(target.read_text())


def test_errors_leave_stdout_empty_and_preserve_output(tmp_path, capsys):
    source = tmp_path / "bad.json"
    source.write_text('{"password":"DoNotExpose999!", broken')
    target = tmp_path / "actions.json"
    target.write_text("previous output")
    assert main([str(source), "--output", str(target)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err
    assert "DoNotExpose999" not in output.err
    assert target.read_text() == "previous output"


def test_fallback_notice_uses_stderr(tmp_path, monkeypatch, capsys):
    from james.llm_classifier import LocalLLMClassifier

    def fail(*args):
        raise TimeoutError("secret provider error")

    monkeypatch.setattr(LocalLLMClassifier, "analyze", fail)
    monkeypatch.chdir(tmp_path)
    assert (
        main(
            [
                str(SOURCE),
                "--backend",
                "llm",
                "--env-file",
                str(SOURCE.parent / "env/.env.example"),
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert len(json.loads(output.out)) == 8
    assert "8" in output.err and "fallback" in output.err.lower()
    assert "secret provider error" not in output.err


def test_rule_container_path_does_not_require_ollama(tmp_path):
    target = tmp_path / "actions.json"
    env = {**os.environ, "PATH": "/nonexistent"}
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "james.container",
            "james-challenge.json",
            "--backend",
            "rules",
            "--output",
            str(target),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()
    assert target.exists()
