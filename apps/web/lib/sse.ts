export type SSEEvent = { event: string; data: string };

/** Incremental parser for a text/event-stream body (fetch + POST, which EventSource can't do). */
export function createSSEParser(onEvent: (e: SSEEvent) => void) {
  let buf = "";
  let lastWasCR = false;
  return (chunk: string) => {
    // CRLF, CR and LF all end a line. A CR always ends one; when a chunk
    // ends in CR, an LF at the start of the next chunk belongs to it.
    let text = lastWasCR && chunk.startsWith("\n") ? chunk.slice(1) : chunk;
    if (chunk.length) lastWasCR = chunk.endsWith("\r");
    text = text.replace(/\r\n?/g, "\n");
    buf += text;
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith(":")) continue;
        const [field, ...rest] = line.split(":");
        const value = rest.join(":").replace(/^ /, "");
        if (field === "event") event = value;
        else if (field === "data") data.push(value);
      }
      if (data.length) onEvent({ event, data: data.join("\n") });
    }
  };
}

export async function postSSE(url: string, body: unknown, onEvent: (e: SSEEvent) => void, signal?: AbortSignal, headers?: Record<string, string>) {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body), signal });
  if (!res.ok || !res.body) {
    let msg = `Request failed (${res.status}).`;
    try { msg = (await res.json()).detail ?? msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  const feed = createSSEParser(onEvent);
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      feed(value);
    }
  } finally {
    reader.releaseLock();
  }
}
