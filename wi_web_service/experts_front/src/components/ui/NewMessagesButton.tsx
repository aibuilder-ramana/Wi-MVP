// design-system/components/NewMessagesButton/README.md
// "↓ New messages": floats above the composer when a message arrives while you are reading older ones.
import { ChevronDownIcon } from "./icons";

export function NewMessagesButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="action-text absolute bottom-3 left-1/2 inline-flex min-h-touch -translate-x-1/2 items-center gap-1.5 rounded-pill bg-brand-blue px-4 whitespace-nowrap text-white shadow-card animate-[wiPop_0.25s_ease-out] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
    >
      <ChevronDownIcon size={18} />
      New messages
    </button>
  );
}
