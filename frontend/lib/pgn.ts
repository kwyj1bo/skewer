// PGN text helpers shared by every exporter.

/** A tag value: backslash and quote escaped, line breaks removed. */
export function pgnTag(name: string, value: string): string {
  const v = value.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/[\r\n]+/g, " ");
  return `[${name} "${v}"]`;
}

/** A {comment}: braces cannot be escaped in PGN, so they are dropped. */
export function pgnComment(text: string): string {
  const t = text.replace(/[{}]/g, "").replace(/[\r\n]+/g, " ").trim();
  return t ? `{${t}}` : "";
}
