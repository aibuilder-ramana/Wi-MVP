// design-system/components/NavRow/README.md
// A card-shaped link to another screen: icon tile, title, one line of
// detail, chevron. Used for the sections of the Expert area.
import Link from "next/link";
import type { ReactNode } from "react";
import { ChevronRightIcon } from "./icons";
import { IconTile } from "./SelectableCard";

export function NavRow({ href, icon, title, detail }: { href: string; icon: ReactNode; title: string; detail: string }) {
  return (
    <Link
      href={href}
      className="flex items-center gap-3 rounded-xl border border-border-subtle bg-surface-card p-3.5 text-ink no-underline hover:border-brand-blue hover:text-ink"
    >
      <IconTile>{icon}</IconTile>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="label">{title}</span>
        <span className="caption break-words text-text-secondary">{detail}</span>
      </span>
      <ChevronRightIcon size={18} className="text-text-muted" />
    </Link>
  );
}
