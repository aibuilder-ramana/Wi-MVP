// design-system/components/JoinCard/README.md
// The Google Meet room of one consultation (D41). The backend decides the
// state; this only draws it: disabled before it opens (with the local hour),
// the link while it is open, and the ended/canceled line afterwards.
import { Button } from "./Button";

type JoinCardState = "not_yet" | "open" | "closed" | "canceled";

export function JoinCard({
  state,
  opensAt,
  meetUrl,
  compact = false,
}: {
  state: JoinCardState;
  /** ISO instant when the room opens ("Opens at 10:20 AM" in the device zone). */
  opensAt: string;
  /** The link; only used while `state === "open"`. */
  meetUrl: string | null;
  /** A shorter button, for inside a chat bubble. */
  compact?: boolean;
}) {
  const size = compact ? "compact" : "default";
  if (state === "not_yet") {
    const time = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" })
      .format(new Date(opensAt));
    return (
      <Button variant="secondary" size={size} disabled hint={`Opens at ${time}`}>
        Join Google Meet
      </Button>
    );
  }
  if (state === "open") {
    return meetUrl ? (
      <Button href={meetUrl} external size={size}>
        Join Google Meet
      </Button>
    ) : null;
  }
  return (
    <p className="caption m-0 text-text-secondary">
      {state === "closed" ? "This consultation has ended." : "This consultation was canceled."}
    </p>
  );
}
