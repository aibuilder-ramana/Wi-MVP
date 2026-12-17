"use client";
// The left panel of a single-task page on a wide screen (owner, 2026-12-17: "a
// desktop page covers the whole page, not a phone view"). Sign-up steps, the
// login and the legal pages: the page splits in two, this panel on the left
// (the Wi mark, where you are in the sign-up, or what Wi offers an expert) and
// the task on the right. A phone never shows it.
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { CalendarIcon, CheckIcon, Logo, MessageCircleIcon, ShieldCheckIcon, cn } from "@/components/ui";
import { useLoadedExpert } from "@/lib/expert/store";
import { stepsFor, type StepSlug } from "@/lib/onboarding/steps";

// In-between screens: never listed as a step of their own.
const HIDDEN: StepSlug[] = ["otp", "reading", "ready"];

export function FocusRail() {
  const pathname = usePathname() ?? "";
  const features = useLoadedExpert().expert?.features;
  const slug = pathname.startsWith("/onboarding/") ? (pathname.split("/")[2] as StepSlug) : null;
  const steps = stepsFor(features).filter((s) => !HIDDEN.includes(s.slug));
  // otp counts as phone, reading as linkedin, ready as the last step done.
  const current = slug === "otp" ? "phone" : slug === "reading" ? "linkedin" : slug;
  const at = slug === "ready" ? steps.length : steps.findIndex((s) => s.slug === current);
  const inSignUp = slug !== null && at !== -1;

  return (
    <div className="flex h-full w-full flex-col px-10 py-9 xl:px-14">
      <div className="flex items-center gap-2">
        <Logo size={26} />
        <span className="text-[16px] font-semibold tracking-[-0.01em] text-ink">Wi</span>
        <span className="rounded-pill bg-surface-card px-2 py-0.5 text-[11.5px] font-medium text-text-secondary ring-1 ring-border-subtle">Experts</span>
      </div>

      <div className="flex flex-1 flex-col justify-center gap-8 py-10">
        {inSignUp ? (
          <>
            <div className="flex flex-col gap-2">
              <p className="m-0 text-[13px] font-medium text-text-muted">Join Wi as an expert</p>
              <h2 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.02em] text-ink">
                {at >= steps.length ? "You're all set" : `Step ${at + 1} of ${steps.length}`}
              </h2>
            </div>
            <ol className="m-0 flex list-none flex-col p-0">
              {steps.map((s, i) => {
                const done = i < at;
                const now = i === at;
                return (
                  <li key={s.slug} className="relative flex gap-3.5 pb-6 last:pb-0">
                    {i < steps.length - 1 && (
                      <span aria-hidden className={cn("absolute left-[13px] top-8 h-[calc(100%-28px)] w-px", done ? "bg-brand-blue" : "bg-border-subtle")} />
                    )}
                    <span className={cn("relative flex size-7 shrink-0 items-center justify-center rounded-full text-[12.5px] font-semibold",
                                        done ? "bg-brand-blue text-white"
                                          : now ? "bg-surface-card text-brand-blue ring-2 ring-brand-blue"
                                            : "bg-surface-card text-text-muted ring-1 ring-border-subtle")}>
                      {done ? <CheckIcon size={14} /> : i + 1}
                    </span>
                    <span aria-current={now ? "step" : undefined}
                          className={cn("pt-1 text-[14.5px]", now ? "font-semibold text-ink" : done ? "text-text-secondary" : "text-text-muted")}>
                      {s.title}
                    </span>
                  </li>
                );
              })}
            </ol>
          </>
        ) : (
          <>
            <h2 className="m-0 max-w-[360px] text-[30px] font-semibold leading-9 tracking-[-0.025em] text-ink">
              Share what you know with people who need it.
            </h2>
            <ul className="m-0 flex list-none flex-col gap-5 p-0">
              <Point icon={<MessageCircleIcon />} title="Chat with people" detail="Questions come to you in one place, on the web and WhatsApp." />
              <Point icon={<CalendarIcon />} title="Paid calls on your calendar" detail="You set the prices and the hours people can book." />
              <Point icon={<ShieldCheckIcon />} title="Verified by Wi" detail="People see a profile they can trust." />
            </ul>
          </>
        )}
      </div>

      <p className="m-0 flex gap-4 text-[12.5px] text-text-muted">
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
        <span className="text-[14.5px] font-medium text-ink">{title}</span>
        <span className="text-[13.5px] leading-5 text-text-secondary">{detail}</span>
      </span>
    </li>
  );
}
