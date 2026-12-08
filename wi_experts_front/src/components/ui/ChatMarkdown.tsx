// design-system/components/ChatMarkdown/README.md
// The AI twin's text: simple Markdown (bold, italic, lists, links, code), never HTML.
// Everything is built from React elements out of a parsed tree (markdown.ts), so a message
// can't inject markup. External links open in a new tab with rel="noopener noreferrer";
// links to this app (/c/..., /experts/...) call `onInternalLink` and stay in the tab.
"use client";

import { Fragment, type ReactNode } from "react";
import { cn } from "./cn";
import { classifyHref, parseMarkdown, type Inline } from "./markdown";

const linkClass =
  "text-brand-blue underline underline-offset-2 wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue";

function renderInline(
  nodes: Inline[],
  origin: string,
  onInternalLink: ((path: string) => void) | undefined,
  prefix: string,
): ReactNode {
  return nodes.map((node, i) => {
    const key = `${prefix}${i}`;
    switch (node.t) {
      case "text":
        return <Fragment key={key}>{renderLines(node.v)}</Fragment>;
      case "strong":
        return <strong key={key}>{renderInline(node.c, origin, onInternalLink, `${key}.`)}</strong>;
      case "em":
        return <em key={key}>{renderInline(node.c, origin, onInternalLink, `${key}.`)}</em>;
      case "code":
        return (
          <code key={key} className="rounded-sm bg-tint-blue-soft px-1 font-medium break-words">
            {node.v}
          </code>
        );
      case "link": {
        const target = classifyHref(node.href, origin);
        const label = renderInline(node.c, origin, onInternalLink, `${key}.`);
        if (!target) return <Fragment key={key}>{label}</Fragment>;
        if (target.kind === "internal") {
          return (
            <a
              key={key}
              href={target.path}
              className={linkClass}
              onClick={(e) => {
                // A plain click stays in the app; ctrl/cmd/middle click keeps the browser's own behaviour.
                if (!onInternalLink || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
                e.preventDefault();
                onInternalLink(target.path);
              }}
            >
              {label}
            </a>
          );
        }
        return (
          <a key={key} href={target.href} target="_blank" rel="noopener noreferrer" className={linkClass}>
            {label}
          </a>
        );
      }
    }
  });
}

/** A single newline inside a paragraph is a line break. */
function renderLines(text: string): ReactNode {
  const lines = text.split("\n");
  return lines.map((line, i) => (
    <Fragment key={i}>
      {i > 0 && <br />}
      {line}
    </Fragment>
  ));
}

export function ChatMarkdown({
  text,
  onInternalLink,
  className,
}: {
  text: string;
  /** Called with the path (`/c/abc`, `/experts/chat?c=..`) of a link to this app. Without it, the browser follows the link. */
  onInternalLink?: (path: string) => void;
  className?: string;
}) {
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const blocks = parseMarkdown(text);
  return (
    <div className={cn("flex min-w-0 flex-col gap-2 wrap-anywhere", className)}>
      {blocks.map((block, i) => {
        const key = `b${i}`;
        if (block.t === "p") {
          return (
            <p key={key} className="m-0">
              {renderInline(block.c, origin, onInternalLink, `${key}.`)}
            </p>
          );
        }
        if (block.t === "pre") {
          return (
            <pre key={key} className="caption m-0 overflow-x-auto rounded-sm bg-tint-blue-soft p-2 whitespace-pre-wrap">
              {block.v}
            </pre>
          );
        }
        const List = block.t === "ol" ? "ol" : "ul";
        return (
          <List
            key={key}
            start={block.t === "ol" && block.start !== 1 ? block.start : undefined}
            className={cn("m-0 flex flex-col gap-1 pl-5", block.t === "ol" ? "list-decimal" : "list-disc")}
          >
            {block.items.map((item, j) => (
              <li key={j} className="pl-0.5">
                {renderInline(item, origin, onInternalLink, `${key}.${j}.`)}
              </li>
            ))}
          </List>
        );
      })}
    </div>
  );
}
