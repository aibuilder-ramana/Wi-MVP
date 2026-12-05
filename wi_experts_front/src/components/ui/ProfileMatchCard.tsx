// design-system/components/ProfileMatchCard/README.md
// "Is this you?": a profile Wi found, big enough to recognize yourself at a
// glance. Display only — the confirmation is the footer CTA.
import type { ReactNode } from "react";
import { Avatar } from "./Avatar";
import { cn } from "./cn";

export function ProfileMatchCard({
  overline,
  badge,
  name,
  photo,
  headline,
  place,
  selected,
}: {
  overline: string;
  badge?: ReactNode;
  name: string;
  photo?: string;
  headline?: string;
  place?: string;
  /** Selected while the footer CTA confirms this profile. */
  selected?: boolean;
}) {
  return (
    <section
      aria-label={overline}
      className={cn(
        "flex flex-col gap-3.5 rounded-xl p-4 transition-colors animate-[wiPop_0.3s_ease-out]",
        selected ? "border-emphasis border-brand-blue bg-tint-selected" : "border border-border-subtle bg-surface-card",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <p className="type-overline m-0 uppercase text-brand-blue">{overline}</p>
        {badge}
      </div>
      <div className="flex items-center gap-3.5">
        <Avatar name={name} src={photo} size="lg" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="h3 m-0 text-ink">{name}</p>
          {headline && <p className="body m-0 text-ink-strong-blue">{headline}</p>}
          {place && <p className="caption m-0 text-text-muted">{place}</p>}
        </div>
      </div>
    </section>
  );
}
