// design-system/components/ConnectionBanner/README.md
// The "Connecting…" strip under the header of the chats area (00-producto.md §8).
import { Spinner } from "./Spinner";

export function ConnectionBanner({ label = "Connecting…" }: { label?: string }) {
  return (
    <div
      role="status"
      className="caption flex items-center justify-center gap-2 border-b border-border-subtle bg-warning-tint px-5 py-1.5 text-warning-ink"
    >
      <Spinner size={12} />
      <span>{label}</span>
    </div>
  );
}
