import { describe, expect, it } from "vitest";
import { readSSE, SSEParser } from "./parseSSE";

describe("SSEParser", () => {
  it("parses a complete message", () => {
    const messages = new SSEParser().push('event: token\ndata: {"text":"hi"}\n\n');
    expect(messages).toEqual([{ event: "token", data: '{"text":"hi"}' }]);
  });

  it("handles messages split across chunks", () => {
    const parser = new SSEParser();
    expect(parser.push("event: tok")).toEqual([]);
    expect(parser.push("en\ndata: 1\n")).toEqual([]);
    expect(parser.push("\nevent: done\ndata: 2\n\n")).toEqual([
      { event: "token", data: "1" },
      { event: "done", data: "2" },
    ]);
  });

  it("handles crlf, comments, multi-line data and default event", () => {
    const messages = new SSEParser().push(": ping\r\n\r\ndata: a\r\ndata: b\r\n\r\n");
    expect(messages).toEqual([{ event: "message", data: "a\nb" }]);
  });

  it("keeps only one leading space of the value", () => {
    expect(new SSEParser().push("data:  x\n\n")).toEqual([{ event: "message", data: " x" }]);
  });
});

describe("readSSE", () => {
  it("reads messages from a stream, even when a chunk splits a multi-byte character", async () => {
    const bytes = new TextEncoder().encode('event: token\ndata: {"text":"é"}\n\nevent: done\ndata: {}\n\n');
    const cut = bytes.indexOf(0xc3) + 1; // between the two bytes of "é"
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, cut));
        controller.enqueue(bytes.slice(cut));
        controller.close();
      },
    });
    const events: string[] = [];
    for await (const m of readSSE(body)) events.push(`${m.event}:${m.data}`);
    expect(events).toEqual(['token:{"text":"é"}', "done:{}"]);
  });
});
