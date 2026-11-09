"""Run James with all non-loopback Python networking blocked (Ollama remains local)."""

import argparse
import ipaddress
import socket
from pathlib import Path

from james.config import Settings, load_settings
from james.llm_classifier import LocalLLMClassifier
from james.loaders import atomic_json, load_input
from james.pipeline import evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    args = parser.parse_args()
    original_connect = socket.socket.connect
    original_resolve = socket.getaddrinfo
    attempts = []

    def local(host):
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def connect(sock, address):
        if isinstance(address, tuple) and not local(address[0]):
            attempts.append("blocked_connection")
            raise OSError("Non-loopback networking blocked by offline check")
        return original_connect(sock, address)

    def resolve(host, *rest, **kwargs):
        if not local(host):
            attempts.append("blocked_dns")
            raise OSError("External DNS blocked by offline check")
        return original_resolve(host, *rest, **kwargs)

    settings = (
        load_settings(Path("env/.env"), host="http://localhost:11434", fallback="error")
        if args.backend == "llm"
        else Settings()
    )
    socket.socket.connect = connect
    socket.getaddrinfo = resolve
    try:
        run = evaluate(
            load_input(Path("james-challenge.json")),
            LocalLLMClassifier(settings) if args.backend == "llm" else None,
            settings,
        )
        if attempts:
            raise RuntimeError("Unexpected external network attempt")
    finally:
        socket.socket.connect = original_connect
        socket.getaddrinfo = original_resolve
    report = {
        "backend": args.backend,
        "messages": len(run.results),
        "external_network_attempts": len(attempts),
        "rule_fallbacks": sum(t["fallback"] is not None for t in run.traces),
        "scope": "Python DNS and socket connections; host and Ollama daemon not sandboxed",
    }
    atomic_json(Path(f"artifacts/offline-check-{args.backend}.json"), report)
    print(report)


if __name__ == "__main__":
    main()
