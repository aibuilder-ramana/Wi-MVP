// design-system/components/ReadOnlyFooter/README.md
// In place of the Composer in a chat that is read-only here (the Wi row): one line saying where the
// conversation goes on, and the button that goes there.
import type { ReactNode } from "react";

export function ReadOnlyFooter({ note, children }: { note: string; /** The one primary Button. */ children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 border-t border-border-subtle bg-surface-card p-3 pb-safe">
      <p className="caption m-0 text-center text-text-secondary">{note}</p>
      {children}
    </div>
  );
}
