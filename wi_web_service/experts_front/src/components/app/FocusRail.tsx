"use client";
// The left panel of a page on its own on a wide screen (legal pages): the Wi
// mark and what Wi offers an expert. A phone never shows it.
import Link from "next/link";
import type { ReactNode } from "react";
import { CalendarIcon, Logo, MessageCircleIcon, ShieldCheckIcon } from "@/components/ui";

export function FocusRail() {
  return (
    <div className="flex h-full w-full flex-col px-10 py-9 xl:px-14">
      <div className="flex items-center gap-2">
        <Logo size={26} />
        <span className="label text-ink">Wi</span>
        <span className="tag rounded-pill bg-surface-card px-2 py-0.5 text-text-secondary ring-1 ring-border-subtle">Experts</span>
      </div>
      <div className="flex flex-1 flex-col justify-center gap-8 py-10">
        <h2 className="h1 m-0 max-w-[360px] text-ink">
          Share what you know with people who need it.
        </h2>
        <ul className="m-0 flex list-none flex-col gap-5 p-0">
          <Point icon={<MessageCircleIcon />} title="Chat with people" detail="Questions come to you in one place, on the web and WhatsApp." />
          <Point icon={<CalendarIcon />} title="Paid calls on your calendar" detail="You set the prices and the hours people can book." />
          <Point icon={<ShieldCheckIcon />} title="Verified by Wi" detail="People see a profile they can trust." />
        </ul>
      </div>
      <p className="caption m-0 flex gap-4 text-text-muted">
        <Link href="/legal/privacy" className="text-text-muted no-underline hover:text-ink">Privacy</Link>
        <Link href="/legal/terms" className="text-text-muted no-underline hover:text-ink">Terms</Link>
      </p>
    </div>
  );
}

function Point({ icon, title, detail }: { icon: ReactNode; title: string; detail: string }) {
  return (
    <li className="flex gap-3.5">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-card text-ink ring-1 ring-border-subtle [&_svg]:size-[17px]">{icon}</span>
      <span className="flex flex-col gap-0.5">
        <span className="label text-ink">{title}</span>
        <span className="caption text-text-secondary">{detail}</span>
      </span>
    </li>
  );
}
