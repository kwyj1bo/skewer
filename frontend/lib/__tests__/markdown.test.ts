import { describe, expect, it } from "vitest";
import { boldSpans, parseMarkdown } from "../markdown";

describe("parseMarkdown", () => {
  it("parses headings, paragraphs and lists", () => {
    const b = parseMarkdown("# Title\n\nSome text\nmore.\n- one\n- two\n\n## Next\n<script>x</script>");
    expect(b.map((x) => x.kind)).toEqual(["h1", "p", "ul", "h2", "p"]);
    expect(b[1].text).toBe("Some text more.");
    expect(b[2].items).toEqual(["one", "two"]);
    expect(b[4].text).toBe("<script>x</script>"); // stays text; React escapes it
  });
  it("splits bold spans", () => {
    expect(boldSpans("a **b** c")).toEqual([{ text: "a ", bold: false }, { text: "b", bold: true }, { text: " c", bold: false }]);
  });
});
