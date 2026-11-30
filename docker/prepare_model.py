"""Build-time only: download the configured model before creating the offline runtime."""

import os
import subprocess
import time
from urllib.request import ProxyHandler, build_opener

server = subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    opener = build_opener(ProxyHandler({}))
    for _ in range(300):
        if server.poll() is not None:
            raise RuntimeError("Ollama exited while preparing model")
        try:
            with opener.open("http://127.0.0.1:11434/api/tags", timeout=1):
                break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError("Ollama build readiness timed out")
    subprocess.run(["ollama", "pull", os.environ["PREPARE_MODEL"]], check=True)
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()
