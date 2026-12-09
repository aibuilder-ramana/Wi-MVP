// design-system/components/Avatar/README.md
// A round photo, or the person's initials on tint-blue when there's none.
import { cn } from "./cn";
import { Logo } from "./Logo";

/** Shown when a person has no name (the caller may pass it too). Initials: "WU". */
export const NO_NAME = "Wi user";

/**
 * Initials: the first letter of each of the first two words.
 * "Arjun Mehta" -> "AM", "Arjun" -> "A", "" -> "WU" (from "Wi user").
 */
export const initials = (name: string) => {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const source = words.length > 0 ? words : NO_NAME.split(" ");
  return source
    .slice(0, 2)
    .map((w) => Array.from(w)[0] ?? "")
    .join("")
    .toUpperCase();
};

type AvatarSize = "sm" | "md" | "list" | "lg";

const boxes: Record<AvatarSize, string> = {
  sm: "size-5 tag",
  md: "size-11 label",
  // Chat list rows (token size-avatar-list, 48px).
  list: "size-avatar-list label",
  lg: "size-15 h3",
};

export function Avatar({
  name,
  src,
  size = "md",
  logo = false,
}: {
  /** Used for the initials. No name? Pass "Wi user" (shows "WU"). */
  name: string;
  src?: string;
  size?: AvatarSize;
  /** The Wi agent: the Wi mark instead of a photo or initials. */
  logo?: boolean;
}) {
  const box = boxes[size];
  if (logo) {
    return (
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-full border border-border-subtle bg-surface-card",
          box,
        )}
      >
        <Logo alt="" className="size-3/5" />
      </span>
    );
  }
  if (src) {
    // eslint-disable-next-line @next/next/no-img-element -- external profile photos
    return <img src={src} alt="" className={cn("shrink-0 rounded-full object-cover", box)} />;
  }
  return (
    <span
      aria-hidden="true"
      className={cn("inline-flex shrink-0 items-center justify-center rounded-full bg-tint-blue text-brand-blue", box)}
    >
      {initials(name)}
    </span>
  );
}
