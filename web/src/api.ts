import { readSSE } from "./parseSSE";
import type { DoneInfo, Doc, Source } from "./types";

const BASE = "/api"; // the vite dev server proxies this to the agent (see vite.config.ts)

async function failure(res: Response): Promise<Error> {
  let detail = res.statusText;
  try {
    const body = await res.json();
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    /* not json */
  }
  return new Error(detail || `request failed (${res.status})`);
}

export async function listDocuments(): Promise<Doc[]> {
  const res = await fetch(`${BASE}/documents`);
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function uploadDocument(file: File): Promise<Doc> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${BASE}/documents`, { method: "POST", body: form });
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function deleteDocument(id: string): Promise<void> {
  const res = await fetch(`${BASE}/documents/${id}`, { method: "DELETE" });
  if (!res.ok && res.status !== 404) throw await failure(res);
}

export interface QueryHandlers {
  onSources(sources: Source[]): void;
  onToken(text: string): void;
  onDone(info: DoneInfo): void;
  onError(message: string): void;
}

/** POSTs a question and dispatches the sse events it streams back. Aborting stops it quietly. */
export async function streamQuery(question: string, signal: AbortSignal, handlers: QueryHandlers): Promise<void> {
  try {
    const res = await fetch(`${BASE}/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
    if (!res.ok || !res.body) throw await failure(res);
    for await (const { event, data } of readSSE(res.body)) {
      const payload = JSON.parse(data);
      if (event === "sources") handlers.onSources(payload.sources);
      else if (event === "token") handlers.onToken(payload.text);
      else if (event === "done") handlers.onDone(payload);
      else if (event === "error") handlers.onError(payload.message);
    }
  } catch (err) {
    if (signal.aborted) return;
    handlers.onError(err instanceof Error ? err.message : String(err));
  }
}
