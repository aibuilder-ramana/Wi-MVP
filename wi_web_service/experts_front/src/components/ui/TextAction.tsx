// design-system/components/TextAction/README.md
// A quiet text button inside a card ("Edit", "Add expertise", "Add +"):
// action-text (13px) in brand-blue, optional icon before or after the label. Sits at the right of the line it acts on
// (a name, a section label) without making that line taller: the 44px hit
// area (size-touch) comes from a ::before 12px above and below the text.
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "./cn";

type TextActionProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  children: ReactNode;
  icon?: ReactNode;
  /** Icon after the label ("Add +", "More ▾"). */
  iconAfter?: boolean;
};

export function TextAction({ children, icon, iconAfter, className, type = "button", ...rest }: TextActionProps) {
  return (
    <button
      type={type}
      className={cn(
        "action-text relative -mr-1 flex shrink-0 items-center gap-1 px-1 text-brand-blue before:absolute before:inset-x-0 before:-inset-y-3 hover:text-ink disabled:cursor-not-allowed disabled:text-disabled-ink",
        className,
      )}
      {...rest}
    >
      {!iconAfter && icon}
      {children}
      {iconAfter && icon}
    </button>
  );
}
