// design-system/components/StagePills/README.md
// Prepare · Join · Review: where the consultation is right now. Indicators only
// in v0 (no taps): the current pill is blue, the others neutral.
import { cn } from "./cn";

export type ConsultationStage = "before" | "now" | "after";

const STEPS = ["Prepare", "Join", "Review"] as const;

export function StagePills({ stage }: { stage: ConsultationStage }) {
  const active = stage === "before" ? 0 : stage === "now" ? 1 : 2;
  return (
    <ol aria-label="Consultation stage" className="m-0 flex list-none gap-2 p-0">
      {STEPS.map((label, i) => (
        <li
          key={label}
          aria-current={i === active ? "step" : undefined}
          className={cn(
            // The same 1px border on every pill keeps all three the same height; flex centers the text.
            "tag flex flex-1 items-center justify-center rounded-pill border px-3 py-1.5 text-center",
            i === active
              ? "border-brand-blue bg-brand-blue text-white"
              : "border-border-subtle bg-surface-card text-text-secondary",
          )}
        >
          {label}
        </li>
      ))}
    </ol>
  );
}
