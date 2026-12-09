// design-system/components/Ticks/README.md
// Delivery ticks of MY message, like WhatsApp: 1 grey = sent, 2 grey =
// delivered, 2 green = read by the AI twin, 2 blue = read by a person.
import { CheckCheckIcon, CheckIcon, ClockIcon } from "./icons";
import { cn } from "./cn";

export type TickStatus = "sending" | "sent" | "delivered" | "read-ai" | "read-human";

const spec: Record<TickStatus, { Icon: typeof CheckIcon; label: string; color: string }> = {
  sending: { Icon: ClockIcon, label: "Sending", color: "text-tick-sent" },
  sent: { Icon: CheckIcon, label: "Sent", color: "text-tick-sent" },
  delivered: { Icon: CheckCheckIcon, label: "Delivered", color: "text-tick-sent" },
  "read-ai": { Icon: CheckCheckIcon, label: "Read by the AI twin", color: "text-tick-read-ai" },
  "read-human": { Icon: CheckCheckIcon, label: "Read", color: "text-tick-read-human" },
};

// One token set: the ticks pass 3:1 on white, on my bubble and on chat-surface.
export function Ticks({ status, className }: { status: TickStatus; className?: string }) {
  const { Icon, label, color } = spec[status];
  return (
    <span role="img" aria-label={label} className={cn("inline-flex shrink-0", color, className)}>
      <Icon size={16} />
    </span>
  );
}
