// design-system/components/SetupSteps/README.md
// The expert's way to being bookable and paid, as one card: each step with
// its state, and the next one highlighted. Steps that open later can't be
// tapped.
import Link from "next/link";
import { CheckIcon, ChevronRightIcon, ClockIcon, LockIcon } from "./icons";
import { cn } from "./cn";

export type SetupStepStatus = "done" | "next" | "review" | "later";

export type SetupStep = {
  title: string;
  /** One line: what's left, or the result ("Payouts to UPI · ar•••@okhdfc"). */
  detail: string;
  status: SetupStepStatus;
  href?: string;
};

export function SetupSteps({ steps, label }: { steps: SetupStep[]; label: string }) {
  return (
    <ol
      aria-label={label}
      className="m-0 flex list-none flex-col overflow-hidden rounded-xl border border-border-subtle bg-surface-card p-0"
    >
      {steps.map((s, i) => {
        const body = (
          <>
            <Marker status={s.status} n={i + 1} />
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className={cn("label", s.status === "later" ? "text-text-muted" : "text-ink")}>{s.title}</span>
              <span
                className={cn(
                  "caption",
                  s.status === "done" && "text-success-ink",
                  s.status === "next" && "text-brand-blue",
                  s.status === "review" && "text-text-secondary",
                  s.status === "later" && "text-text-muted",
                )}
              >
                {s.detail}
              </span>
            </span>
            {s.status === "later" ? (
              <LockIcon size={16} className="text-text-muted" />
            ) : (
              s.href && <ChevronRightIcon size={18} className="text-text-muted" />
            )}
          </>
        );
        const row = cn(
          "flex min-h-touch items-center gap-3 px-3.5 py-3 text-left no-underline",
          s.status === "next" && "bg-tint-selected",
        );
        return (
          <li key={s.title} className={cn(i > 0 && "border-t border-border-subtle")}>
            {s.href && s.status !== "later" ? (
              <Link href={s.href} className={cn(row, "hover:bg-tint-selected")}>
                {body}
              </Link>
            ) : (
              <div className={row}>{body}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function Marker({ status, n }: { status: SetupStepStatus; n: number }) {
  const base = "inline-flex size-8 shrink-0 items-center justify-center rounded-full";
  if (status === "done")
    return (
      <span className={cn(base, "bg-success text-white")}>
        <CheckIcon size={16} strokeWidth={3} />
        <span className="sr-only">Done:</span>
      </span>
    );
  if (status === "review")
    return (
      <span className={cn(base, "bg-tint-blue text-brand-blue")}>
        <ClockIcon size={16} />
        <span className="sr-only">In review:</span>
      </span>
    );
  return (
    <span
      className={cn(
        base,
        "label",
        status === "next" ? "bg-brand-blue text-white" : "border-2 border-border-dashed text-text-muted",
      )}
    >
      {n}
      <span className="sr-only">{status === "next" ? "Next step:" : "Later:"}</span>
    </span>
  );
}
