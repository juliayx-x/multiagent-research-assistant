import { afterEach, describe, expect, it, vi } from "vitest";
import { currentUser, listDocuments, login, setUnauthorizedHandler, streamQuery } from "./api";

function respond(status: number, body: unknown = {}) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(() => {});
});

describe("session handling", () => {
  it("calls the unauthorized handler when an api call gets 401", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    respond(401, { detail: "not signed in" });
    await expect(listDocuments()).rejects.toThrow("not signed in");
    expect(handler).toHaveBeenCalledOnce();
  });

  it("does not treat a wrong password as an expired session", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    respond(401, { detail: "wrong email or password" });
    await expect(login("a@b.co", "x")).rejects.toThrow("wrong email or password");
    expect(handler).not.toHaveBeenCalled();
  });

  it("currentUser is null when signed out and the user when signed in", async () => {
    respond(401);
    expect(await currentUser()).toBeNull();
    respond(200, { id: "1", email: "a@b.co" });
    expect(await currentUser()).toEqual({ id: "1", email: "a@b.co" });
  });
});

describe("streamQuery", () => {
  it("sends the mode and dispatches step, sources, token and done events", async () => {
    const sse = [
      'event: step\ndata: {"id":1,"role":"planner","status":"start","detail":"","ms":0}\n\n',
      'event: sources\ndata: {"sources":[]}\n\n',
      'event: token\ndata: {"text":"hi"}\n\n',
      'event: done\ndata: {"cited":[],"tokens_in":1,"tokens_out":1,"latency_ms":5,"run_id":null,"steps":3,"revised":false}\n\n',
    ].join("");
    const fetchMock = vi.fn(async () => new Response(sse, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const seen: string[] = [];
    await streamQuery("q", "agent", new AbortController().signal, {
      onStep: (s) => seen.push(`step:${s.role}`),
      onSources: () => seen.push("sources"),
      onToken: (t) => seen.push(`token:${t}`),
      onDone: (d) => seen.push(`done:${d.steps}`),
      onError: (m) => seen.push(`error:${m}`),
    });
    expect(seen).toEqual(["step:planner", "sources", "token:hi", "done:3"]);
    expect(JSON.parse((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body as string)).toEqual({
      question: "q",
      mode: "agent",
    });
  });
});
