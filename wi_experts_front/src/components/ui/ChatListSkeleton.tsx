// design-system/components/ChatListSkeleton/README.md
// The chat list while it loads: grey rows with the shape of ChatListItem.
import { cn } from "./cn";

export function ChatListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading chats">
      <ul aria-hidden="true" className="m-0 p-0">
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} className="flex min-h-touch list-none items-center gap-3 border-b border-border-subtle bg-surface-card px-4 py-3">
            <span className="size-avatar-list shrink-0 animate-pulse rounded-full bg-border-subtle" />
            <span className="flex min-w-0 flex-1 flex-col gap-2">
              <span className={cn("h-3.5 animate-pulse rounded-pill bg-border-subtle", i % 2 ? "w-2/5" : "w-1/2")} />
              <span className={cn("h-3 animate-pulse rounded-pill bg-border-subtle", i % 3 ? "w-4/5" : "w-3/5")} />
            </span>
            <span className="h-3 w-10 shrink-0 animate-pulse rounded-pill bg-border-subtle" />
          </li>
        ))}
      </ul>
    </div>
  );
}
