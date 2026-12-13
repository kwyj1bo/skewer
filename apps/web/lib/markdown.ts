export type Block = { kind: "h1" | "h2" | "p" | "ul"; text: string; items?: string[] };

/** A tiny, safe Markdown subset for model-written text: headings, paragraphs and lists. Rendered as React text, never HTML. */
export function parseMarkdown(md: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: string[] | null = null;
  const flush = () => {
    if (para.length) blocks.push({ kind: "p", text: para.join(" ") });
    if (list) blocks.push({ kind: "ul", text: "", items: list });
    para = [];
    list = null;
  };
  for (const raw of md.split("\n")) {
    const line = raw.trim();
    if (!line) { flush(); continue; }
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    if (h) { flush(); blocks.push({ kind: h[1].length === 1 ? "h1" : "h2", text: h[2] }); continue; }
    const li = /^[-*]\s+(.*)$/.exec(line);
    if (li) {
      if (para.length) { blocks.push({ kind: "p", text: para.join(" ") }); para = []; }
      (list ??= []).push(li[1]);
      continue;
    }
    if (list) flush();
    para.push(line);
  }
  flush();
  return blocks;
}

/** Splits **bold** spans. */
export function boldSpans(text: string): { text: string; bold: boolean }[] {
  return text.split(/(\*\*[^*]+\*\*)/).filter(Boolean).map((t) =>
    t.startsWith("**") && t.endsWith("**") ? { text: t.slice(2, -2), bold: true } : { text: t, bold: false });
}
