// design-system/components/Avatar/README.md
// A round photo, or the person's initials on tint-blue when there's none.
import { cn } from "./cn";

export const initials = (name: string) =>
  name
    .trim()
    .split(/\s+/)
    .map((w) => w[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();

export function Avatar({ name, src, size = "md" }: { name: string; src?: string; size?: "sm" | "md" | "lg" }) {
  const box = { sm: "size-5 tag", md: "size-11 label", lg: "size-15 h3" }[size];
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
