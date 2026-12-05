// design-system/components/ProgressSteps/README.md
// 3–4 steps that reflect REAL progress — never fake long waits.
import { CheckIcon } from "./icons";
import { Spinner } from "./Spinner";
import { cn } from "./cn";

export type StepStatus = "waiting" | "working" | "done";
export type Step = { label: string; status: StepStatus };

export function ProgressSteps({ steps }: { steps: Step[] }) {
  return (
    <ol aria-live="polite" className="m-0 flex list-none flex-col gap-3 p-0">
      {steps.map((s) => (
        <li
          key={s.label}
          className={cn(
            "body flex items-center gap-3",
            s.status === "waiting" ? "text-text-muted" : "text-ink",
          )}
        >
          <span className="inline-flex size-6 shrink-0 items-center justify-center">
            {s.status === "waiting" && (
              <span className="size-5 rounded-full border-2 border-border-dashed" />
            )}
            {s.status === "working" && <Spinner size={20} className="text-brand-blue" />}
            {s.status === "done" && (
              <span className="inline-flex size-5 items-center justify-center rounded-full bg-success text-white animate-[wiShow_0.3s_ease-out]">
                <CheckIcon size={12} strokeWidth={3} />
              </span>
            )}
          </span>
          <span>{s.label}</span>
          <span className="sr-only">
            {s.status === "done" ? "done" : s.status === "working" ? "in progress" : "waiting"}
          </span>
        </li>
      ))}
    </ol>
  );
}
