# build context: the repo root (docker build -f agent/Dockerfile .)
# one image for the agent (uvicorn) and the worker (python -m worker.main); the command picks which.
FROM python:3.12-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# locked runtime deps without dev tools. The lock pulls cuda builds of torch on linux (several GB);
# take torch from the cpu-only wheel index instead and drop the nvidia/triton packages.
RUN uv venv /opt/venv \
 && VIRTUAL_ENV=/opt/venv uv pip install --no-cache torch --index-url https://download.pytorch.org/whl/cpu \
 && uv export --frozen --no-dev --no-emit-project --no-hashes \
      | grep -Ev '^(torch|triton|nvidia-|cuda-)' > requirements.txt \
 && VIRTUAL_ENV=/opt/venv uv pip install --no-cache -r requirements.txt

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /models /app && chown app /models
COPY --from=deps /opt/venv /opt/venv
WORKDIR /app
COPY rag ./rag
COPY agent ./agent
COPY worker ./worker
COPY db ./db
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/models \
    TOKENIZERS_PARALLELISM=false
USER app
EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz', timeout=4)" || exit 1
CMD ["uvicorn", "agent.app:app", "--host", "0.0.0.0", "--port", "8000"]
