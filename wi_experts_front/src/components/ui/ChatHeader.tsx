// design-system/components/ChatHeader/README.md
// The top of a chat, like WhatsApp/Telegram: back (left arrow), avatar, name + a line under
// it (headline, or "typing…"), and on the right a ⋮ menu (user), the twin
// switch (expert) or nothing (Wi).
import type { ReactNode } from "react";
import { Avatar } from "./Avatar";
import { ArrowLeftIcon, BotIcon } from "./icons";
import { Menu, type MenuItem } from "./Menu";
import { Switch } from "./Switch";

type Common = {
  /** Name shown big. No name (expert's view of a user): "Wi user". */
  name: string;
  avatarSrc?: string;
  /** Someone is writing (or the twin is generating): replaces the line under the name. */
  typing?: boolean;
  onBack: () => void;
  backLabel?: string;
};

type ChatHeaderProps =
  | (Common & {
      /** The user's view of an expert chat: name, headline, ⋮ menu. */
      variant: "user";
      headline?: string;
      menuItems: MenuItem[];
    })
  | (Common & {
      /** The expert's view: name of the user and the twin switch. */
      variant: "expert";
      twin: { on: boolean; onChange: (on: boolean) => void; disabled?: boolean };
      /**
       * With the calendar flag: the visible "AI twin" label becomes a bot icon and the
       * screen's ⋮ goes after the switch, so both fit in 360px. Off: today's header.
       */
      compact?: boolean;
      menuItems?: MenuItem[];
    })
  | (Common & {
      /** The Wi agent: logo, "Wi", nothing on the right. */
      variant: "wi";
    });

export function ChatHeader(props: ChatHeaderProps) {
  const { variant, name, avatarSrc, typing = false, onBack, backLabel = "Back to chats" } = props;
  const line = typing ? "typing…" : variant === "user" ? props.headline : undefined;
  let right: ReactNode = null;
  if (variant === "user") right = <Menu items={props.menuItems} label="Chat options" />;
  if (variant === "expert") {
    right = (
      <>
        {props.compact ? (
          <BotIcon aria-hidden="true" className="shrink-0 text-text-secondary" />
        ) : (
          <span className="action-text shrink-0 text-text-secondary">AI twin</span>
        )}
        <Switch hideLabel label="AI twin answers in this chat" checked={props.twin.on} disabled={props.twin.disabled} onChange={props.twin.onChange} />
        {props.compact && <Menu items={props.menuItems ?? []} label="Chat options" />}
      </>
    );
  }

  return (
    <header className="flex min-h-16 items-center gap-1 border-b border-border-subtle bg-surface-card pr-2 pl-1">
      <button
        type="button"
        aria-label={backLabel}
        onClick={onBack}
        className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
      >
        <ArrowLeftIcon size={24} />
      </button>
      <Avatar name={name} src={avatarSrc} logo={variant === "wi"} size="md" />
      <div className="ml-2 flex min-w-0 flex-1 flex-col">
        <h1 className="header-title m-0 truncate text-ink">{name}</h1>
        <p aria-live="polite" className={typing ? "caption m-0 truncate text-brand-blue" : "caption m-0 truncate text-text-secondary"}>
          {line}
        </p>
      </div>
      {right}
    </header>
  );
}

/** The header while the chat loads: the back arrow and grey placeholders for the avatar and the name. */
export function ChatHeaderSkeleton({ onBack, backLabel = "Back to chats" }: { onBack: () => void; backLabel?: string }) {
  return (
    <header className="flex min-h-16 items-center gap-1 border-b border-border-subtle bg-surface-card pr-2 pl-1">
      <button
        type="button"
        aria-label={backLabel}
        onClick={onBack}
        className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
      >
        <ArrowLeftIcon size={24} />
      </button>
      <span aria-hidden="true" className="size-11 shrink-0 animate-pulse rounded-full bg-border-subtle" />
      <span aria-hidden="true" className="ml-2 flex flex-1 flex-col gap-2">
        <span className="h-3.5 w-2/5 animate-pulse rounded-pill bg-border-subtle" />
        <span className="h-3 w-3/5 animate-pulse rounded-pill bg-border-subtle" />
      </span>
    </header>
  );
}
