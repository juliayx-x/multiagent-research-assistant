import { describe, expect, it } from "vitest";
import { splitCitations } from "./citations";

describe("splitCitations", () => {
  it("splits text around markers", () => {
    expect(splitCitations("It cut error by 45% [1].")).toEqual([
      { type: "text", text: "It cut error by 45% " },
      { type: "cite", n: 1 },
      { type: "text", text: "." },
    ]);
  });

  it("handles adjacent and multi-digit markers", () => {
    expect(splitCitations("a[1][12]")).toEqual([
      { type: "text", text: "a" },
      { type: "cite", n: 1 },
      { type: "cite", n: 12 },
    ]);
  });

  it("leaves text without markers alone, and ignores non-numeric brackets", () => {
    expect(splitCitations("no cites [a] here")).toEqual([{ type: "text", text: "no cites [a] here" }]);
    expect(splitCitations("")).toEqual([]);
  });
});
