"use client";
// The bottom of the menu, the same in the user app and the expert app (owner, 2026-12-18:
// "this part should remain consistent, from both user and expert view"). The expert app
// has a copy: user_front/src/components/wi/Account.tsx - change both together.
//   ViewSwitch  User | Expert, for someone who is both (the other app: a full load)
//   AccountChip their Google photo, else initials on their own colour; name; sign out
import Link from "next/link";
import { LogOutIcon, UserIcon, cn } from "@/components/ui";

const AVATAR_COLOURS = ["var(--avatar-1)", "var(--avatar-2)", "var(--avatar-3)", "var(--avatar-4)", "var(--avatar-5)", "var(--avatar-6)", "var(--avatar-7)", "var(--avatar-8)"];

export type AccountPerson = { name: string | null; avatar_url?: string | null; avatar_seed?: string };

/** Their Google photo, else their initials (or a person) on a colour of their own, the same every visit. */
export function PersonAvatar({ person, size = 28, className }: { person: AccountPerson | null; size?: number; className?: string }) {
  if (person?.avatar_url) {
    // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL, not a local asset
    return <img src={person.avatar_url} alt="" width={size} height={size} referrerPolicy="no-referrer"
                className={cn("shrink-0 rounded-pill object-cover", className)} style={{ width: size, height: size }} />;
  }
  const seed = person?.avatar_seed ?? "0";
  const colour = AVATAR_COLOURS[[...seed].reduce((n, c) => n + c.charCodeAt(0), 0) % AVATAR_COLOURS.length];
  const initials = (person?.name ?? "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("");
  return (
    <span aria-hidden="true" className={cn("inline-flex shrink-0 items-center justify-center rounded-pill font-semibold text-white", className)}
          style={{ width: size, height: size, background: colour, fontSize: Math.round(size * 0.4) }}>
      {initials || <UserIcon size={Math.round(size / 2)} />}
    </span>
  );
}

export function ViewSwitch({ active }: { active: "user" | "expert" }) {
  const on = "rounded-pill bg-surface-card py-1.5 text-ink no-underline shadow-sm";
  const off = "rounded-pill py-1.5 text-text-secondary no-underline hover:text-ink";
  return (
    <div role="group" aria-label="Switch view" className="label grid grid-cols-2 rounded-pill bg-surface-sunk p-0.5 text-center">
      {/* The user app is another app (the site root): a full load. */}
      {active === "user" ? <span aria-current="page" className={on}>User</span> : <a href="/" className={off}>User</a>}
      {active === "expert" ? <span aria-current="page" className={on}>Expert</span> : <Link href="/me" className={off}>Expert</Link>}
    </div>
  );
}

export function AccountChip({ person, collapsed = false, onSignOut }: {
  person: AccountPerson | null; collapsed?: boolean; onSignOut: () => void;
}) {
  return (
    <div className={cn("flex items-center gap-2.5 rounded-md",
                       collapsed ? "flex-col" : "h-11 border border-border-subtle bg-surface-card pl-2 pr-0.5")}>
      <span title={collapsed ? person?.name || "You" : undefined}><PersonAvatar person={person} size={24} /></span>
      {!collapsed && <span className="label min-w-0 flex-1 truncate text-ink">{person?.name || "You"}</span>}
      <button type="button" aria-label="Sign out" title="Sign out" onClick={onSignOut}
              className="flex size-9 items-center justify-center rounded-md text-text-secondary hover:bg-surface-sunk hover:text-ink">
        <LogOutIcon size={15} />
      </button>
    </div>
  );
}
