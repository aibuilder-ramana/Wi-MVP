// design-system/components/SystemMessage/README.md
// A small centred line in the chat: "Priya paused the AI twin".
import type { ReactNode } from "react";

export function SystemMessage({ children }: { children: ReactNode }) {
  return (
    <p className="caption m-0 max-w-[88%] self-center rounded-pill border border-border-info bg-tint-blue-soft px-3 py-1 text-center text-ink-strong-blue">
      {children}
    </p>
  );
}
