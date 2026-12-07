// A small, safe Markdown reader for the AI twin's messages (design-system/components/ChatMarkdown).
//
// It never produces HTML: it returns a tree of plain nodes that ChatMarkdown.tsx turns into React
// elements, so raw HTML typed (or injected) in a message is shown as text, never run.
// Supported: paragraphs (a single newline is a line break), `-` `*` `+` bullets, `1.` numbered lists,
// **bold**, *italic*, `code`, fenced code, [links](url) and bare http(s) links, `#` headings (drawn as
// bold text). Tables, images and HTML are not supported on purpose (00-producto.md §5.3).

export type Inline =
  | { t: "text"; v: string }
  | { t: "strong"; c: Inline[] }
  | { t: "em"; c: Inline[] }
  | { t: "code"; v: string }
  | { t: "link"; href: string; c: Inline[] };

export type Block =
  | { t: "p"; c: Inline[] }
  | { t: "ul"; items: Inline[][] }
  | { t: "ol"; start: number; items: Inline[][] }
  | { t: "pre"; v: string };

const MAX_DEPTH = 3;

const INLINE_RULES: Array<{ kind: "code" | "link" | "strong" | "em" | "url"; re: RegExp }> = [
  { kind: "code", re: /`([^`\n]+)`/ },
  { kind: "link", re: /\[([^\]\n]+)\]\(([^)\s]+)\)/ },
  { kind: "strong", re: /\*\*(?=\S)([\s\S]+?)(?<=\S)\*\*/ },
  { kind: "strong", re: /(?<![\w])__(?=\S)([\s\S]+?)(?<=\S)__(?![\w])/ },
  { kind: "em", re: /\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*/ },
  { kind: "em", re: /(?<![\w])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w])/ },
  { kind: "url", re: /https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"*_]/ },
];

export function parseInline(text: string, depth = 0): Inline[] {
  const out: Inline[] = [];
  let rest = text;
  while (rest.length > 0) {
    let best: { kind: (typeof INLINE_RULES)[number]["kind"]; match: RegExpExecArray } | null = null;
    for (const { kind, re } of INLINE_RULES) {
      const match = re.exec(rest);
      if (match && (best === null || match.index < best.match.index)) best = { kind, match };
    }
    if (!best) {
      out.push({ t: "text", v: rest });
      break;
    }
    const { kind, match } = best;
    if (match.index > 0) out.push({ t: "text", v: rest.slice(0, match.index) });
    const inner = (s: string) => (depth + 1 < MAX_DEPTH ? parseInline(s, depth + 1) : [{ t: "text", v: s } as Inline]);
    if (kind === "code") out.push({ t: "code", v: match[1] });
    else if (kind === "link") out.push({ t: "link", href: match[2], c: inner(match[1]) });
    else if (kind === "url") out.push({ t: "link", href: match[0], c: [{ t: "text", v: match[0] }] });
    else if (kind === "strong") out.push({ t: "strong", c: inner(match[1]) });
    else out.push({ t: "em", c: inner(match[1]) });
    rest = rest.slice(match.index + match[0].length);
  }
  return out;
}

const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBERED = /^\s*(\d{1,3})[.)]\s+(.*)$/;
const HEADING = /^\s{0,3}#{1,6}\s+(.*)$/;
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/;
const FENCE = /^\s*```/;

export function parseMarkdown(source: string): Block[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  let list: { ordered: boolean; start: number; items: string[] } | null = null;

  const flushParagraph = () => {
    if (paragraph.length) blocks.push({ t: "p", c: parseInline(paragraph.join("\n")) });
    paragraph = [];
  };
  const flushList = () => {
    if (list) {
      const items = list.items.map((item) => parseInline(item));
      blocks.push(list.ordered ? { t: "ol", start: list.start, items } : { t: "ul", items });
    }
    list = null;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (FENCE.test(line)) {
      flushParagraph();
      flushList();
      const code: string[] = [];
      i++;
      while (i < lines.length && !FENCE.test(lines[i])) code.push(lines[i++]);
      blocks.push({ t: "pre", v: code.join("\n") });
      continue;
    }
    if (line.trim() === "") {
      flushParagraph();
      flushList();
      continue;
    }
    if (RULE.test(line)) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push({ t: "p", c: [{ t: "strong", c: parseInline(heading[1].trim()) }] });
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    if (bullet || numbered) {
      flushParagraph();
      const ordered = numbered !== null;
      if (list && list.ordered !== ordered) flushList();
      if (!list) list = { ordered, start: numbered ? Number(numbered[1]) : 1, items: [] };
      list.items.push((bullet ? bullet[1] : numbered![2]).trim());
      continue;
    }
    // A plain line after a list that is indented continues the last item; anything else ends the list.
    if (list && /^\s+\S/.test(line)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`;
      continue;
    }
    flushList();
    paragraph.push(line.trimEnd());
  }
  flushParagraph();
  flushList();
  return blocks;
}

// ------------------------------------------------------------------ links

export type LinkTarget =
  /** A page of this app (or a short link): navigate in the same tab. `path` includes the query. */
  | { kind: "internal"; path: string }
  /** Anything else on the web: a new tab with `noopener noreferrer`. */
  | { kind: "external"; href: string };

/** The in-app routes a message may link to: short links (`/c/{token}`) and the app (`/experts/...`). */
const INTERNAL_PREFIXES = ["/c/", "/experts/"];

/**
 * Decides what a link in a message may do. Returns null for anything unsafe (`javascript:`, `data:`,
 * other root paths, control characters): the caller then shows only the text.
 * `origin` is this page's origin: absolute links to it that point at an in-app route are internal too.
 */
export function classifyHref(href: string, origin: string): LinkTarget | null {
  const value = href.trim();
  if (!value || /[\u0000-\u001f\u007f\\]/.test(value)) return null;
  if (value.startsWith("/")) {
    if (value.startsWith("//")) return null;
    return INTERNAL_PREFIXES.some((p) => value.startsWith(p)) ? { kind: "internal", path: value } : null;
  }
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol === "mailto:") return { kind: "external", href: url.href };
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (origin && url.origin === origin && INTERNAL_PREFIXES.some((p) => url.pathname.startsWith(p))) {
    return { kind: "internal", path: `${url.pathname}${url.search}` };
  }
  return { kind: "external", href: url.href };
}
