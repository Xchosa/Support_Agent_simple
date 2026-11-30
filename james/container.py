"""One-container CPU runner: start local Ollama, run the CLI, reap both processes."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from .config import load_settings


class Stopped(Exception):
    def __init__(self, signum):
        self.signum = signum


def stop_process(process):
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        process.wait()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    parser.add_argument(
        "--serve", action="store_true", help="Wait for explicit processing commands"
    )
    parser.add_argument("--env-file", type=Path, default=Path("env/.env"))
    args, _ = parser.parse_known_args(argv)
    server = app = None
    app_env = os.environ.copy()
    previous = {}

    def interrupted(signum, frame):
        raise Stopped(signum)

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, interrupted)
        if (args.serve or args.backend == "llm") and "--help" not in argv and "-h" not in argv:
            port = int(os.environ.get("JAMES_OLLAMA_PORT", "11434"))
            if not 1 <= port <= 65535:
                raise ValueError("Invalid local port")
            host = f"http://127.0.0.1:{port}"
            settings = load_settings(args.env_file, host=host)
            timeout = float(os.environ.get("JAMES_STARTUP_TIMEOUT", "120"))
            if not 0 < timeout <= 600:
                raise ValueError("Invalid startup timeout")
            server = subprocess.Popen(
                ["ollama", "serve"],
                env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}"},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            deadline = time.monotonic() + timeout
            opener = build_opener(ProxyHandler({}))
            while True:
                if server.poll() is not None:
                    print("James container: OLLAMA_START_FAILED", file=sys.stderr)
                    return 2
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print("James container: OLLAMA_START_TIMEOUT", file=sys.stderr)
                    return 2
                try:
                    with opener.open(host + "/api/tags", timeout=min(1, remaining)) as response:
                        models = json.load(response)["models"]
                    available = {item["name"] for item in models}
                    model = settings.model if ":" in settings.model else settings.model + ":latest"
                    if model not in available:
                        print(
                            "James container: MODEL_NOT_PREPARED; rebuild the image with the selected model.",
                            file=sys.stderr,
                        )
                        return 2
                    break
                except (OSError, ValueError, KeyError, TypeError):
                    time.sleep(min(0.1, max(0, deadline - time.monotonic())))
            if args.serve:
                print("James ready; waiting for explicit processing commands.", flush=True)
                server.wait()
                print("James container: OLLAMA_STOPPED", file=sys.stderr)
                return 2
            app_env["OLLAMA_HOST"] = host
        app = subprocess.Popen(
            [sys.executable, "-m", "james", *argv], env=app_env, start_new_session=True
        )
        while app.poll() is None:
            if server is not None and server.poll() is not None:
                print("James container: OLLAMA_STOPPED", file=sys.stderr)
                return 2
            time.sleep(0.05)
        return app.returncode if app.returncode >= 0 else 128 - app.returncode
    except Stopped as exc:
        return 128 + exc.signum
    except (OSError, ValueError):
        print("James container: STARTUP_CONFIGURATION_ERROR", file=sys.stderr)
        return 2
    finally:
        for signum in previous:
            signal.signal(signum, signal.SIG_IGN)
        stop_process(app)
        stop_process(server)
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == "__main__":
    raise SystemExit(main())
