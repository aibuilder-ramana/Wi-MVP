// design-system/components/TypingIndicator/README.md
// "Thinking" spinner inside the twin's bubble while its reply is generated.
import { Spinner } from "./Spinner";

export function TypingIndicator({ label = "AI twin is thinking" }: { label?: string }) {
  return (
    <span role="status" className="inline-flex items-center py-0.5">
      <Spinner size={18} />
      <span className="sr-only">{label}</span>
    </span>
  );
}
