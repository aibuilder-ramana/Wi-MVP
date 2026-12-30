// Fails when a screen restates what the design system owns: type sizes, colors, radii.
// Runs in `npm run lint` of both apps. A real exception (a third party's brand colors)
// carries `ds-allow: reason` on the same line or the line above.
// `node check.mjs --update` rewrites the baseline after you remove generic sizes.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const sources = ["experts_front/src", "user_front/src"];
const baselineFile = join(here, "check-baseline.json");

const rules = [
  [/(?<![\w-])text-\[[\d.]+(px|rem|em)\]/, "hand-written text size: use a type role (.body, .label, .h1...)"],
  [/(?<![\w&/-])#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])/, "hand-written color: use a token"],
  [/(?<![\w-])rounded(-[a-z]+)?-(\[[^\]]+\]|2xl|3xl)/, "radius outside the system: use rounded-sm/md/lg/xl/pill"],
  [/border-radius:\s*[\d.]+(px|rem|em|%)/, "hand-written radius: use var(--radius-*)"],
  [/(?<![\w-])(font-size:\s*[\d.]|font:\s*[^;]*\d(px|rem))/, "hand-written font: use var(--text-*)"],
];
// Tailwind's own sizes (text-sm...) skip the type roles. Old ones are counted per file
// in the baseline; the count may only go down.
const generic = /(?<![\w-])text-(xs|sm|base|lg|xl|[2-6]xl)(?![\w-])/g;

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
const counts = {};
for (const file of sources.flatMap((dir) => files(join(root, dir)))) {
  const name = relative(root, file);
  const raw = readFileSync(file, "utf8").split("\n");
  code(raw.join("\n")).split("\n").forEach((line, i) => {
    const found = line.match(generic);
    if (found) counts[name] = (counts[name] ?? 0) + found.length;
    if (raw[i].includes("ds-allow:") || raw[i - 1]?.includes("ds-allow:")) return;
    for (const [pattern, message] of rules) {
      const hit = line.match(pattern);
      if (hit) errors.push(`${name}:${i + 1}  ${hit[0].trim()}  ${message}`);
    }
  });
}

if (process.argv.includes("--update")) {
  writeFileSync(baselineFile, JSON.stringify(counts, Object.keys(counts).sort(), 2) + "\n");
} else {
  const baseline = JSON.parse(readFileSync(baselineFile, "utf8"));
  for (const [name, count] of Object.entries(counts)) {
    if (count > (baseline[name] ?? 0)) {
      errors.push(`${name}  ${count} generic text sizes (baseline ${baseline[name] ?? 0}): use a type role`);
    }
  }
}

if (errors.length) {
  console.error(`Design system check failed (${errors.length}):\n  ${errors.join("\n  ")}`);
  process.exit(1);
}
console.log("Design system check passed.");
