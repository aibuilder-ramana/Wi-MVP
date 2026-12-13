import { cn } from "./cn";

/** Small circular spinner. Inherits color from currentColor. */
export function Spinner({ size = 16, className }: { size?: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-block shrink-0 rounded-full border-2 border-current border-r-transparent animate-[wiSpin_0.8s_linear_infinite]",
        className,
      )}
      style={{ width: size, height: size }}
    />
  );
}
