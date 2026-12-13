// design-system/components/ComingSoon/README.md
// A whole tab that is not open yet: the tab's icon, its title and one calm
// line. No calls, no empty states of the feature behind it.
import type { ReactNode } from "react";

export function ComingSoon({ icon, title }: { icon: ReactNode; title: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 py-10 text-center">
      <span
        aria-hidden
        className="inline-flex size-14 items-center justify-center rounded-full bg-tint-blue text-brand-blue"
      >
        {icon}
      </span>
      <h1 className="h1 m-0 text-ink">{title}</h1>
      <p className="body-lg m-0 text-text-secondary">Coming soon.</p>
      <p className="caption m-0 text-text-muted">We&apos;ll let you know when it&apos;s ready.</p>
    </div>
  );
}
