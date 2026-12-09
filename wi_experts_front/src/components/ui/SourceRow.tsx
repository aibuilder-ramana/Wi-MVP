// design-system/components/SourceRow/README.md
// One source of the twin: its type, its status and whose voice it is. Tapping
// opens the points Wi learned from it for review.
import Link from "next/link";
import { ChevronRightIcon, FolderIcon, LinkIcon, UserIcon, VideoIcon } from "./icons";
import { IconTile } from "./SelectableCard";
import { cn } from "./cn";

export type SourceKind = "link" | "file" | "video" | "profile";
export type SourceRole = "own" | "reference";
export type SourceStatus = "reading" | "review" | "active" | "failed";

const roleLabels: Record<SourceRole, string> = {
  own: "I made this",
  reference: "Someone I follow",
};

const statusLabels: Record<SourceStatus, string> = {
  reading: "Reading…",
  review: "To review",
  active: "Active",
  failed: "Couldn't read",
};

const statusStyles: Record<SourceStatus, string> = {
  reading: "bg-tint-blue text-brand-blue",
  review: "bg-warning-tint text-warning-ink",
  active: "bg-success-tint text-success-ink",
  failed: "border border-danger bg-surface-card text-danger-text",
};

function SourceIcon({ kind }: { kind: SourceKind }) {
  if (kind === "video") return <VideoIcon />;
  if (kind === "file") return <FolderIcon />;
  if (kind === "profile") return <UserIcon />;
  return <LinkIcon />;
}

export function SourceRow({
  href,
  title,
  kind,
  role,
  status,
  detail,
}: {
  href?: string;
  title: string;
  kind: SourceKind;
  role: SourceRole;
  status: SourceStatus;
  /** Extra line, such as "12 points". */
  detail?: string;
}) {
  const content = (
    <>
      <IconTile>
        <SourceIcon kind={kind} />
      </IconTile>
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="label truncate text-ink">{title}</span>
        <span className="flex flex-wrap items-center gap-1.5">
          <span className={cn("tag rounded-pill px-2 py-0.5", statusStyles[status])}>{statusLabels[status]}</span>
          <span className="caption truncate text-text-secondary">
            {roleLabels[role]}
            {detail ? ` · ${detail}` : ""}
          </span>
        </span>
      </span>
      {href && <ChevronRightIcon size={18} className="shrink-0 text-text-muted" />}
    </>
  );
  const classes = "flex w-full items-center gap-3 rounded-xl border border-border-subtle bg-surface-card p-3.5 text-left text-ink no-underline";
  if (href) {
    return (
      <Link href={href} className={cn(classes, "hover:border-brand-blue hover:text-ink")}>
        {content}
      </Link>
    );
  }
  return <div className={classes}>{content}</div>;
}
