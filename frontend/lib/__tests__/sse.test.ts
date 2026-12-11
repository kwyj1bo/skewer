import { describe, expect, it } from "vitest";
import { createSSEParser, type SSEEvent } from "../sse";

describe("createSSEParser", () => {
  it("parses events split across chunks", () => {
    const got: SSEEvent[] = [];
    const feed = createSSEParser((e) => got.push(e));
    feed("event: route\r\ndata: {\"a\":1}\r\n\r\nevent: ans");
    feed("wer\ndata: {\"text\":\"x: y\"}\n\n: ping\n\n");
    expect(got).toEqual([{ event: "route", data: "{\"a\":1}" }, { event: "answer", data: "{\"text\":\"x: y\"}" }]);
  });
});
