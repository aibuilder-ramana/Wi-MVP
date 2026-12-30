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

// The look of the filled and outlined variants is design-system/components.css (.wi-btn),
// shared with the user app. "link" is a text action, not a box.
const variants: Record<Variant, string> = {
  primary: "wi-btn wi-btn--primary w-full",
  secondary: "wi-btn wi-btn--secondary w-full",
  danger: "wi-btn wi-btn--danger w-full",
  link: "link-text inline-flex min-h-touch items-center justify-center gap-2 self-center px-2 text-brand-blue no-underline hover:text-ink",
};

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
    variants[variant],
    size === "compact" && variant !== "link" && "wi-btn--compact",
    showDisabled && href && "wi-btn--disabled",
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
