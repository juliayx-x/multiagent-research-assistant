import { readSSE } from "./parseSSE";
import type { AgentStep, DoneInfo, Doc, QueryMode, Source } from "./types";

const BASE = "/api"; // the vite dev server proxies this to the go gateway (see vite.config.ts)

export interface User {
  id: string;
  email: string;
}

let onUnauthorized: () => void = () => {};

/** called when any api request comes back 401 (session expired or logged out elsewhere) */
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

/** fetch for /api calls: a 401 sends the user back to the login screen */
async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(input, init);
  if (res.status === 401) onUnauthorized();
  return res;
}

async function authRequest(path: string, body?: object): Promise<Response> {
  return fetch(`/auth/${path}`, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
}

/** the signed-in user, or null when there is no valid session */
export async function currentUser(): Promise<User | null> {
  const res = await authRequest("me");
  if (res.status === 401) return null;
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function login(email: string, password: string): Promise<User> {
  const res = await authRequest("login", { email, password });
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function register(email: string, password: string): Promise<User> {
  const res = await authRequest("register", { email, password });
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function logout(): Promise<void> {
  await authRequest("logout", {});
}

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
  const res = await apiFetch(`${BASE}/documents`);
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function uploadDocument(file: File): Promise<Doc> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(`${BASE}/documents`, { method: "POST", body: form });
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function deleteDocument(id: string): Promise<void> {
  const res = await apiFetch(`${BASE}/documents/${id}`, { method: "DELETE" });
  if (!res.ok && res.status !== 404) throw await failure(res);
}

export interface QueryHandlers {
  onStep?(step: AgentStep): void;
  onSources(sources: Source[]): void;
  onToken(text: string): void;
  onDone(info: DoneInfo): void;
  onError(message: string): void;
}

/** POSTs a question and dispatches the sse events it streams back. Aborting stops it quietly. */
export async function streamQuery(
  question: string,
  mode: QueryMode,
  signal: AbortSignal,
  handlers: QueryHandlers,
): Promise<void> {
  try {
    const res = await apiFetch(`${BASE}/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, mode }),
      signal,
    });
    if (!res.ok || !res.body) throw await failure(res);
    for await (const { event, data } of readSSE(res.body)) {
      const payload = JSON.parse(data);
      if (event === "step") handlers.onStep?.(payload);
      else if (event === "sources") handlers.onSources(payload.sources);
      else if (event === "token") handlers.onToken(payload.text);
      else if (event === "done") handlers.onDone(payload);
      else if (event === "error") handlers.onError(payload.message);
    }
  } catch (err) {
    if (signal.aborted) return;
    handlers.onError(err instanceof Error ? err.message : String(err));
  }
}
