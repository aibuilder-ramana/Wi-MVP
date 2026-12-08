// design-system/components/SelectionBar/README.md
// The chat list header in selection mode: ✕ + "3 selected" + actions, and
// an optional "Select all chats" row right under it.
import type { ReactNode } from "react";
import { cn } from "./cn";
import { CheckIcon, CloseIcon } from "./icons";
import { Switch } from "./Switch";

/** A button with an icon (Pin), or an on/off switch (the twin): `switch` is the state it shows and what it asks for. */
export type SelectionAction =
  | { id: string; label: string; icon: ReactNode; onClick: () => void }
  | { id: string; label: string; switch: { checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean } };

export function SelectionBar({
  count,
  onClose,
  actions,
  selectAll,
  closeLabel = "Cancel selection",
}: {
  count: number;
  onClose: () => void;
  actions: SelectionAction[];
  /** Experts only: marks all their chats and leaves only the twin toggle. */
  selectAll?: { checked: boolean; onToggle: () => void; label?: string };
  closeLabel?: string;
}) {
  return (
    <div className="bg-surface-card">
      <header className="flex min-h-16 items-center gap-1 border-b border-border-subtle px-2">
        <button
          type="button"
          aria-label={closeLabel}
          onClick={onClose}
          className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
        >
          <CloseIcon />
        </button>
        <h1 aria-live="polite" className="header-title m-0 flex-1 whitespace-nowrap text-ink">
          {count} selected
        </h1>
        {actions.map((a) =>
          "switch" in a ? (
            <Switch
              key={a.id}
              label={a.label}
              checked={a.switch.checked}
              onChange={a.switch.onChange}
              disabled={a.switch.disabled}
              className="w-auto gap-2 rounded-lg px-1"
            />
          ) : (
            <button
              key={a.id}
              type="button"
              onClick={a.onClick}
              className="action-text inline-flex min-h-touch items-center gap-1.5 rounded-lg px-2.5 text-brand-blue hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
            >
              {a.icon}
              {a.label}
            </button>
          ),
        )}
      </header>
      {selectAll && (
        <button
          type="button"
          role="checkbox"
          aria-checked={selectAll.checked}
          onClick={selectAll.onToggle}
          className="body flex min-h-touch w-full items-center gap-3 border-b border-border-subtle px-4 text-left text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue"
        >
          <span
            aria-hidden="true"
            className={cn(
              "inline-flex size-6 shrink-0 items-center justify-center rounded-full",
              selectAll.checked ? "bg-brand-blue text-white" : "border-emphasis border-border-dashed bg-surface-card",
            )}
          >
            {selectAll.checked && <CheckIcon size={14} strokeWidth={3} />}
          </span>
          {selectAll.label ?? "Select all chats"}
        </button>
      )}
    </div>
  );
}
