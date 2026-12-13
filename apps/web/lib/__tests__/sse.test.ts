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

  it("handles a CRLF split between chunks", () => {
    const got: SSEEvent[] = [];
    const feed = createSSEParser((e) => got.push(e));
    feed("event: answer\r");
    feed("\ndata: 1\r\n\r");
    feed("\nevent: done\rdata: 2\r\r");
    feed("");
    expect(got).toEqual([{ event: "answer", data: "1" }, { event: "done", data: "2" }]);
  });

  it("treats CR, then a lone LF chunk, then LF as two line ends", () => {
    const got: SSEEvent[] = [];
    const feed = createSSEParser((e) => got.push(e));
    feed("data: x\r");
    feed("\n");
    feed("\n");
    expect(got).toEqual([{ event: "message", data: "x" }]);
  });
});
