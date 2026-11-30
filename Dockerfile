# CPU-only runtime: all downloads take place during build, never at startup.
# Ollama 0.12.5: matches the locally verified structured-output behavior.
FROM ollama/ollama@sha256:e43c26d2d1ebc726bc932166d2979086310b2f9c5ccd64fb06b55d1ea2c4f2cc AS ollama
RUN mkdir -p /cpu/lib && cp -a /usr/lib/ollama/*.so* /cpu/lib/

FROM python:3.12-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS base
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=ollama /bin/ollama /usr/local/bin/ollama
COPY --from=ollama /cpu/lib/ /usr/local/lib/ollama/
ENV LD_LIBRARY_PATH=/usr/local/lib/ollama OLLAMA_MODELS=/opt/ollama/models

FROM base AS models
ARG OLLAMA_GENERATION_MODEL
ENV OLLAMA_HOST=127.0.0.1:11434 PREPARE_MODEL=${OLLAMA_GENERATION_MODEL}
COPY docker/prepare_model.py /tmp/prepare_model.py
RUN python /tmp/prepare_model.py

FROM base AS runtime
ARG OLLAMA_GENERATION_MODEL
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp/james \
    OLLAMA_HOST=http://127.0.0.1:11434 OLLAMA_GENERATION_MODEL=${OLLAMA_GENERATION_MODEL} \
    OLLAMA_NO_CLOUD=1 OLLAMA_VULKAN=0
WORKDIR /app
COPY docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY pyproject.toml /app/
COPY james/ /app/james/
RUN pip install --no-cache-dir --no-deps /app
COPY --from=models /opt/ollama/models/ /opt/ollama/models/
USER 1000:1000
ENTRYPOINT ["python", "-m", "james.container"]
CMD ["--serve"]
