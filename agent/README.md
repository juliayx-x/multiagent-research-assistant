# agent

Python FastAPI agent service. Internal only (called by the gateway).

- phase 1: single-shot rag script
- phase 3: `POST /query` streams sse events
- phase 5: planner -> retriever -> writer -> critic loop with tool calling
