// Fails when a screen restates what the design system owns: type sizes, colors, radii.
// Runs in `npm run lint` of both apps. A real exception (a third party's brand colors)
// carries `ds-allow: reason` on the same line or the line above.
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const sources = ["experts_front/src", "user_front/src"];

const rules = [
  [/(?<![\w-])text-\[[\d.]+(px|rem|em)\]/, "hand-written text size: use a type role (.body, .label, .h1...)"],
  [/(?<![\w&/-])#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])/, "hand-written color: use a token"],
  [/(?<![\w-])text-(xs|sm|base|lg|xl|[2-9]xl)(?![\w-])/, "Tailwind size outside the system: use a type role"],
  [/(?<![\w-])(text|bg|border|ring|fill|stroke)-(red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-\d{2,3}/, "Tailwind palette color: use a token"],
  [/(?<![\w-])rounded(-[a-z]+)?-(\[[^\]]+\]|2xl|3xl)/, "radius outside the system: use rounded-sm/md/lg/xl/pill"],
  [/border-radius:\s*[\d.]+(px|rem|em|%)/, "hand-written radius: use var(--radius-*)"],
  [/(?<![\w-])(font-size:\s*[\d.]|font:\s*[^;]*\d(px|rem))/, "hand-written font: use var(--text-*)"],
];
const files = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return files(path);
    return /\.(tsx?|css)$/.test(entry.name) ? [path] : [];
  });

// Comments mention issue numbers and old values: blank them, keeping line numbers.
const code = (text) =>
  text
    .replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, " "))
    .replace(/(^|\s)\/\/.*$/gm, "$1");

const errors = [];
for (const file of sources.flatMap((dir) => files(join(root, dir)))) {
  const name = relative(root, file);
  const raw = readFileSync(file, "utf8").split("\n");
  code(raw.join("\n")).split("\n").forEach((line, i) => {
    if (raw[i].includes("ds-allow:") || raw[i - 1]?.includes("ds-allow:")) return;
    for (const [pattern, message] of rules) {
      const hit = line.match(pattern);
      if (hit) errors.push(`${name}:${i + 1}  ${hit[0].trim()}  ${message}`);
    }
  });
}

if (errors.length) {
  console.error(`Design system check failed (${errors.length}):\n  ${errors.join("\n  ")}`);
  process.exit(1);
}
console.log("Design system check passed.");
