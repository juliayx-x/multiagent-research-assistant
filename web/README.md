# web

React + TypeScript frontend (Vite, Tailwind, vitest).

```bash
make web          # from the repo root: pnpm install + dev server on http://localhost:5173
make web-test
# or inside web/:
pnpm dev | pnpm build | pnpm test | pnpm typecheck
```

Needs the gateway on :8080 (`make gateway`), the agent (`make api`) and the worker (`make worker`) to process uploads. The dev server proxies `/api/*` and `/auth/*` to the gateway on :8080 unchanged (the gateway strips `/api`; see `vite.config.ts`). No env vars.

## what's in it

- sign-in screen (email + password, register toggle). On load the app asks `/auth/me`; any `401` from an api call returns to the sign-in screen. The signed-in email and a Sign out button sit at the bottom of the sidebar. The session is an HttpOnly cookie, so the JavaScript never sees the token.

- left: documents sidebar. Upload or drag-drop PDFs, status badges (`pending`, `processing`, `ready`, `failed`), delete. Polls every 2 s while any document is not finished.
- middle: chat. In agent mode a live step timeline (planner, each search, writer, critic, revise; detail, running or seconds) sits above the answer; a revision clears the draft and rewrites it. The Agent / Simple toggle next to the input picks the mode for the next question (agent is the default; simple is one search and one answer, no timeline). The answer streams in token by token; `[n]` markers become chips you can click. Shows latency and token counts when done, errors inline, and a Stop button (aborts the request). History lives in component state only.
- right: sources for the answer. Title, pages, snippet and score per source; the selected one (from a clicked chip) is highlighted.

`/query` is a POST, so `EventSource` can't be used; `src/parseSSE.ts` parses the event stream from a `fetch` body (tested in `parseSSE.test.ts`). `src/citations.ts` splits answer text into text and `[n]` markers. Event shapes are in [agent/README.md](../agent/README.md).

Talks only to the Go gateway. `StepTimeline.tsx` renders `step` events; `Workspace.tsx` merges them by id.
