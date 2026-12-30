// design-system/components/Button/README.md
import Link from "next/link";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "./cn";
import { Spinner } from "./Spinner";

type Variant = "primary" | "secondary" | "link" | "danger";
/** default = 40px; compact = 36px for in-content CTAs of lower rank. */
type Size = "default" | "compact";

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  variant?: Variant;
  size?: Size;
  children: ReactNode;
  /** 18–20px line icon before the label. */
  icon?: ReactNode;
  /** Shows a spinner; use a present-tense label ("Connecting to Google…"). */
  busy?: boolean;
  /** One line under a disabled button saying what's missing. */
  hint?: string;
  /** Renders a link styled as this button. */
  href?: string;
  /** `href` is a page of the site outside this app (e.g. the Wi app at "/"): a plain <a>, no base path. */
  external?: boolean;
};

const base =
  "inline-flex items-center justify-center gap-2 font-sans text-sm font-semibold leading-tight no-underline transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue";

// Layout and color are split so the disabled state replaces colors only.
const layout: Record<Variant, string> = {
  primary: "w-full rounded-lg",
  secondary: "w-full rounded-lg",
  danger: "w-full rounded-lg",
  link: "link-text min-h-touch self-center px-2",
};

// Both keep a 44px (size-touch) hit area: the ::before extends the button
// 2px (default) or 4px (compact) above and below.
const sizes: Record<Size, string> = {
  default: "relative h-button px-4 before:absolute before:inset-x-0 before:-inset-y-0.5",
  compact: "relative h-button-compact px-4 before:absolute before:inset-x-0 before:-inset-y-1",
};

const colors: Record<Variant, string> = {
  primary: "bg-brand-blue text-white hover:text-white",
  secondary: "border border-border-control bg-surface-card text-ink hover:text-ink",
  danger: "bg-danger text-white hover:text-white",
  link: "text-brand-blue hover:text-ink",
};

const disabledColors = "cursor-not-allowed bg-disabled-fill text-disabled-ink hover:text-disabled-ink";

export function Button({
  variant = "primary",
  size = "default",
  children,
  icon,
  busy = false,
  hint,
  href,
  external = false,
  disabled,
  className,
  type = "button",
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || busy;
  const showDisabled = disabled && variant !== "link";
  const classes = cn(
    base,
    layout[variant],
    variant !== "link" && sizes[size],
    showDisabled ? disabledColors : colors[variant],
    busy && "cursor-progress",
    className,
  );
  const content = (
    <>
      {busy ? <Spinner /> : icon}
      {children}
    </>
  );

  const control = href ? (
    external ? (
      <a href={href} className={classes}>
        {content}
      </a>
    ) : (
      <Link href={href} className={classes}>
        {content}
      </Link>
    )
  ) : (
    <button type={type} disabled={isDisabled} aria-busy={busy || undefined} className={classes} {...rest}>
      {content}
    </button>
  );

  if (!hint || !disabled) return control;
  return (
    <div className="flex w-full flex-col gap-2">
      {control}
      <p className="caption m-0 text-center text-text-muted">{hint}</p>
    </div>
  );
}
