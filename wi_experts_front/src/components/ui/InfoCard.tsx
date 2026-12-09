// design-system/components/InfoCard/README.md
// A placeholder card for screens that are not built yet ("Soon you'll train
// your AI twin here...").
import type { ReactNode } from "react";
import { IconTile } from "./SelectableCard";

export function InfoCard({ icon, title, children }: { icon?: ReactNode; title?: string; children: ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-border-subtle bg-surface-card p-4">
      {icon && <IconTile>{icon}</IconTile>}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {title && <h2 className="label m-0 text-ink">{title}</h2>}
        <p className="body m-0 text-text-secondary">{children}</p>
      </div>
    </div>
  );
}
