// design-system/components/Ticks/README.md
// Delivery ticks of MY message, like WhatsApp: 1 grey = sent, 2 grey =
// delivered, 2 green = read by the AI twin, 2 blue = read by a person.
import { CheckCheckIcon, CheckIcon, ClockIcon } from "./icons";
import { cn } from "./cn";

export type TickStatus = "sending" | "sent" | "delivered" | "read-ai" | "read-human";

const spec: Record<TickStatus, { Icon: typeof CheckIcon; label: string; light: string; onMine: string }> = {
  sending: { Icon: ClockIcon, label: "Sending", light: "text-tick-sent", onMine: "text-tick-sent-on-mine" },
  sent: { Icon: CheckIcon, label: "Sent", light: "text-tick-sent", onMine: "text-tick-sent-on-mine" },
  delivered: { Icon: CheckCheckIcon, label: "Delivered", light: "text-tick-sent", onMine: "text-tick-sent-on-mine" },
  "read-ai": {
    Icon: CheckCheckIcon,
    label: "Read by the AI twin",
    light: "text-tick-read-ai",
    onMine: "text-tick-read-ai-on-mine",
  },
  "read-human": {
    Icon: CheckCheckIcon,
    label: "Read",
    light: "text-tick-read-human",
    onMine: "text-tick-read-human-on-mine",
  },
};

export function Ticks({
  status,
  onMine = false,
  className,
}: {
  status: TickStatus;
  /** True inside my brand-blue bubble: uses the lighter *-on-mine tokens. */
  onMine?: boolean;
  className?: string;
}) {
  const { Icon, label, light, onMine: mine } = spec[status];
  return (
    <span role="img" aria-label={label} className={cn("inline-flex shrink-0", onMine ? mine : light, className)}>
      <Icon size={16} />
    </span>
  );
}
