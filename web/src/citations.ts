export type Segment = { type: "text"; text: string } | { type: "cite"; n: number };

/** Splits answer text into plain text and [n] citation markers ("[1][3]" gives two markers). */
export function splitCitations(text: string): Segment[] {
  const segments: Segment[] = [];
  let last = 0;
  for (const match of text.matchAll(/\[(\d+)\]/g)) {
    if (match.index > last) segments.push({ type: "text", text: text.slice(last, match.index) });
    segments.push({ type: "cite", n: Number(match[1]) });
    last = match.index + match[0].length;
  }
  if (last < text.length) segments.push({ type: "text", text: text.slice(last) });
  return segments;
}
