// design-system/components/GroundingNote/README.md
// Where an answer came from: the expert's sources, the expert's teaching, or
// general knowledge. Shared by AnswerChoice and the training screens.
import { SparkleIcon } from "./icons";
import { cn } from "./cn";

export type Grounding = "sources" | "teaching" | "general";

const labels: Record<Grounding, string> = {
  sources: "From your sources",
  teaching: "From your teaching",
  general: "General knowledge",
};

export function GroundingNote({ grounding, className }: { grounding: Grounding; className?: string }) {
  return (
    <span className={cn("caption inline-flex min-w-0 items-center gap-1.5 text-text-muted", className)}>
      <SparkleIcon size={14} className="shrink-0 text-ai-ink" aria-hidden="true" />
      {labels[grounding]}
    </span>
  );
}
