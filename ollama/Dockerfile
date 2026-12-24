# the official ollama image plus an entrypoint that pulls OLLAMA_MODEL into OLLAMA_MODELS on first start.
# mount a volume (azure files in the cloud) at /models so the pull happens once, not on every restart.
FROM ollama/ollama:latest
COPY entrypoint.sh /entrypoint.sh
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/models \
    OLLAMA_KEEP_ALIVE=-1 \
    OLLAMA_NUM_PARALLEL=1 \
    OLLAMA_MODEL=qwen3:4b
EXPOSE 11434
# ready only after the model is pulled, so the app does not send traffic to an empty ollama
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 CMD test -f /tmp/model-ready && ollama list >/dev/null 2>&1 || exit 1
ENTRYPOINT ["/entrypoint.sh"]
