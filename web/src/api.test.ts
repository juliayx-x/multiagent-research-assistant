import { afterEach, describe, expect, it, vi } from "vitest";
import { currentUser, listDocuments, login, setUnauthorizedHandler } from "./api";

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
