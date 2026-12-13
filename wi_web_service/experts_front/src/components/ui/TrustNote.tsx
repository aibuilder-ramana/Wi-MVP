// design-system/components/TrustNote/README.md
// One reassuring line at the end of a screen's content ("Your digital twin is
// always clearly labeled as AI."). It sits right above the footer when the
// content is short, and after the last block when it scrolls.
import type { ReactNode } from "react";
import { ShieldCheckIcon } from "./icons";

export function TrustNote({ children }: { children: ReactNode }) {
  return (
    <p className="callout-text m-0 mt-auto flex items-center gap-2 text-ink-strong-blue">
      <ShieldCheckIcon size={18} className="shrink-0 text-success" />
      {children}
    </p>
  );
}
