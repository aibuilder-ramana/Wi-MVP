// design-system/components/NextConsultationCard/README.md
// The expert's next consultation: the one card on Calendar with a blue border.
// Texts arrive already formatted (the server sends the expert's time zone).
import type { KeyboardEvent } from "react";
import { Avatar } from "./Avatar";
import { TextAction } from "./TextAction";

type JoinState = "not_yet" | "open" | "closed" | "canceled";

export function NextConsultationCard({
  when,
  name,
  topic,
  avatarSrc,
  duration,
  price,
  onOpen,
  join,
}: {
  /** "NEXT · TODAY 4:00 PM", "NEXT · TOMORROW 10:00 AM" or "STARTING SOON". */
  when: string;
  name: string;
  /** The chat's topic ("Hiring your first engineers"). */
  topic: string;
  avatarSrc?: string;
  /** "30 min". */
  duration: string;
  /** Already formatted: "$90", "₹1,500". */
  price: string;
  onOpen: () => void;
  /** While the Meet room is open, the footer action becomes the link; tapping the card still opens the page. */
  join?: { state: JoinState; meetUrl: string | null } | null;
}) {
  const joinOpen = join?.state === "open" && Boolean(join.meetUrl);
  const openOnKey = (event: KeyboardEvent<HTMLElement>) => {
    if (event.target !== event.currentTarget) return;
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    onOpen();
  };
  return (
    <section
      aria-label="Next consultation"
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={openOnKey}
      className="flex cursor-pointer flex-col gap-3 rounded-xl border-emphasis border-brand-blue bg-surface-card p-4 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
    >
      <p className="type-overline m-0 text-brand-blue">{when}</p>
      <div className="flex items-center gap-3">
        <Avatar name={name} src={avatarSrc} size="list" />
        <div className="flex min-w-0 flex-1 flex-col">
          <p className="label m-0 truncate text-ink">{name}</p>
          <p className="caption m-0 truncate text-text-secondary">{topic}</p>
        </div>
      </div>
      <div className="flex items-center justify-between gap-3">
        <p className="caption m-0 tabular-nums text-text-secondary">
          {duration} · {price}
        </p>
        {joinOpen && join?.meetUrl ? (
          <a
            href={join.meetUrl}
            onClick={(event) => event.stopPropagation()}
            className="link-text relative -mr-1 flex shrink-0 items-center gap-1 px-1 text-brand-blue before:absolute before:inset-x-0 before:-inset-y-3 hover:text-ink"
          >
            Join Google Meet
          </a>
        ) : (
          <TextAction
            onClick={(event) => {
              event.stopPropagation();
              onOpen();
            }}
          >
            Open
          </TextAction>
        )}
      </div>
    </section>
  );
}
