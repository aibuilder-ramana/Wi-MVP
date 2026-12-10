// design-system/components/NextConsultationCard/README.md
// The expert's next consultation: the one card on Calendar with a blue border.
// Texts arrive already formatted (the server sends the expert's time zone).
import { Avatar } from "./Avatar";
import { TextAction } from "./TextAction";

export function NextConsultationCard({
  when,
  name,
  topic,
  avatarSrc,
  duration,
  price,
  onOpen,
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
}) {
  return (
    <section aria-label="Next consultation" className="flex flex-col gap-3 rounded-xl border-emphasis border-brand-blue bg-surface-card p-4">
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
        <TextAction onClick={onOpen}>Open</TextAction>
      </div>
    </section>
  );
}
