# web

React + TypeScript frontend (Vite, Tailwind, vitest).

```bash
make web          # from the repo root: pnpm install + dev server on http://localhost:5173
make web-test
# or inside web/:
pnpm dev | pnpm build | pnpm test | pnpm typecheck
```

Needs the agent running on :8000 (`make api`, plus `make worker` to process uploads). The dev server proxies `/api/*` to `http://localhost:8000/*` (prefix stripped; see `vite.config.ts`). In phase 4 the same `/api` prefix will point at the Go gateway. No env vars.

## what's in it

- left: documents sidebar. Upload or drag-drop PDFs, status badges (`pending`, `processing`, `ready`, `failed`), delete. Polls every 2 s while any document is not finished.
- middle: chat. The answer streams in token by token; `[n]` markers become chips you can click. Shows latency and token counts when done, errors inline, and a Stop button (aborts the request). History lives in component state only.
- right: sources for the answer. Title, pages, snippet and score per source; the selected one (from a clicked chip) is highlighted.

`/query` is a POST, so `EventSource` can't be used; `src/parseSSE.ts` parses the event stream from a `fetch` body (tested in `parseSSE.test.ts`). `src/citations.ts` splits answer text into text and `[n]` markers. Event shapes are in [agent/README.md](../agent/README.md).

Later: agent step timeline (phase 5). Talks only to the Go gateway once it exists.
