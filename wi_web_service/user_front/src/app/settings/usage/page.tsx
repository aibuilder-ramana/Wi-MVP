"use client";
// Settings > Usage & credits (owner, 2026-12-31: "like ChatGPT, where usage appears under
// settings"). Only what GET /api/usage already returns: the balance, where credits went in the
// last 30 days, and the wallet's movements. Never a question or an answer.
import { useEffect, useState } from "react";
import { InfoIcon, MailIcon, Spinner, cn } from "@/components/ui";
import { SettingsHeader } from "@/components/wi/SettingsShell";
import { buttonSecondary } from "@/components/wi/parts";
import { ApiError, apiFetch } from "@/lib/api/client";

type Movement = { at: string; kind: "grant" | "topup" | "purchase" | "charge"; channel: string | null; label: string; credits: string };
export type Usage = {
  enabled: boolean;
  balance: string;
  low: boolean;
  can_buy: boolean;
  support: string;
  totals: { welcome: string; added_by_wi: string; purchased: string; used: string };
  by_activity_30d: { key: "ai" | "web_research"; credits: string }[];
  activity: Movement[];
  next: number | null;
};

const CHANNELS: Record<string, string> = { whatsapp: "WhatsApp", web: "Web", expert: "Expert app" };
const ACTIVITY_NAMES = { ai: "AI processing", web_research: "Web research" } as const;
const TASK_LIMIT = 25;
const num = (value: string) => Number.parseFloat(value) || 0;

export default function UsageSettings() {
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"overview" | "activity">("overview");

  useEffect(() => {
    // ?tab=activity opens the Activity tab (a link can point straight at it).
    const opened = new URLSearchParams(window.location.search).get("tab") === "activity" ? "activity" : "overview";
    apiFetch<Usage>("/api/usage").then((data) => {
      setUsage(data);
      setTab(opened);
    }, (e) =>
      setError(e instanceof ApiError ? e.message : "Wi couldn't load your credits. Try again in a moment."));
  }, []);

  return (
    <>
      <SettingsHeader title="Usage & credits" subtitle="Track your Wi Credits and where they go" />
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}
      {!usage && !error && <Spinner size={24} className="text-brand-blue" />}
      {usage && !usage.enabled && (
        <p className="m-0 text-sm text-text-secondary">Wi Credits aren&apos;t turned on for your account yet.</p>
      )}
      {usage?.enabled && (
        <>
          <div role="tablist" aria-label="Usage" className="flex gap-1">
            {(["overview", "activity"] as const).map((name) => (
              <button key={name} type="button" role="tab" aria-selected={tab === name} onClick={() => setTab(name)}
                      className={cn("h-9 rounded-lg px-3.5 text-sm font-medium",
                                    tab === name ? "bg-surface-subtle text-ink" : "text-text-secondary hover:text-ink")}>
                {name === "overview" ? "Overview" : "Activity"}
              </button>
            ))}
          </div>
          {tab === "overview" ? <Overview usage={usage} /> : <Activity usage={usage} />}
        </>
      )}
    </>
  );
}

function Overview({ usage }: { usage: Usage }) {
  const received = num(usage.totals.welcome) + num(usage.totals.added_by_wi) + num(usage.totals.purchased);
  const left = num(usage.balance);
  const share = received > 0 ? Math.min(1, left / received) : 0;
  const used30 = usage.by_activity_30d.reduce((sum, row) => sum + num(row.credits), 0);
  const getMore = `mailto:${usage.support}?subject=${encodeURIComponent("More Wi Credits")}`;
  return (
    <div className="flex flex-col gap-10">
      {usage.low && (
        <Warning title={`Running low: ${usage.balance} credits left`}
                 text={`Buying credits is coming soon. To get more now, email ${usage.support}.`} />
      )}
      <Section title="Your credits" caption="Welcome credits from Wi. Credits never expire. Buying credits is coming soon.">
        <div className="flex items-center justify-between gap-4 border-t border-border-subtle pt-4">
          <div className="flex flex-col gap-0.5">
            <span className="text-[15px] font-medium text-ink">Wi Credits</span>
            <span className="text-sm text-text-secondary">{received.toFixed(0)} credits received</span>
          </div>
          <a href={getMore} className={buttonSecondary}>
            <MailIcon size={15} />
            Get more
          </a>
        </div>
      </Section>

      <Section title="Balance" caption="What you have left, and how much one task can use.">
        <div className="flex flex-col gap-6 rounded-xl border border-border-subtle p-5">
          <div className="flex flex-col gap-2.5">
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-[15px] font-medium text-ink">Credits left</span>
              <span className="text-sm tabular-nums text-text-secondary">{Math.round(share * 100)}% left</span>
            </div>
            <span className="text-sm tabular-nums text-text-secondary">
              {usage.balance} left · {usage.totals.used} used of {received.toFixed(2)}
            </span>
            <Bar share={share} tone={usage.low ? "warning" : "ink"} />
          </div>
          <div className="flex flex-col gap-1 border-t border-border-subtle pt-5">
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-[15px] font-medium text-ink">Each task</span>
              <span className="text-sm tabular-nums text-text-secondary">up to {TASK_LIMIT} credits</span>
            </div>
            <span className="text-sm text-text-secondary">
              If a task needs more, Wi stops and tells you. You aren&apos;t charged for it.
            </span>
          </div>
        </div>
      </Section>

      <Section title="Where your credits went" caption="The last 30 days">
        <div className="flex flex-col gap-5 border-t border-border-subtle pt-5">
          <div className="flex flex-col">
            <span className="text-[34px] font-semibold leading-10 tabular-nums text-ink">{used30.toFixed(2)}</span>
            <span className="text-sm text-text-secondary">credits used</span>
          </div>
          {usage.by_activity_30d.length ? (
            <ul className="m-0 flex list-none flex-col gap-4 p-0">
              {usage.by_activity_30d.map((row) => (
                <li key={row.key} className="flex flex-col gap-2">
                  <div className="flex items-baseline justify-between gap-4 text-sm">
                    <span className="text-ink">{ACTIVITY_NAMES[row.key]}</span>
                    <span className="tabular-nums text-text-secondary">{row.credits}</span>
                  </div>
                  <Bar share={used30 > 0 ? num(row.credits) / used30 : 0} tone="ink" thin />
                </li>
              ))}
            </ul>
          ) : (
            <p className="m-0 text-sm text-text-secondary">No credits used yet.</p>
          )}
        </div>
      </Section>
    </div>
  );
}

function Activity({ usage }: { usage: Usage }) {
  // 20 movements a page, newest first; "Show more" reads the next page (GET /api/usage?before=).
  const [rows, setRows] = useState(usage.activity);
  const [next, setNext] = useState(usage.next);
  const [busy, setBusy] = useState(false);
  const more = async () => {
    setBusy(true);
    try {
      const page = await apiFetch<Usage>(`/api/usage?before=${next}`);
      setRows((shown) => [...shown, ...page.activity]);
      setNext(page.next);
    } catch {
      // the button stays, so they can try again
    } finally {
      setBusy(false);
    }
  };
  if (!rows.length) return <p className="m-0 text-sm text-text-secondary">Nothing here yet.</p>;
  return (
    <div className="flex flex-col gap-4">
      <ul className="m-0 flex list-none flex-col p-0">
        {rows.map((row, index) => {
          const when = new Date(row.at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
          const where = row.channel ? CHANNELS[row.channel] : null;
          const spent = row.kind === "charge";
          return (
            <li key={`${row.at}-${index}`} className="flex items-center justify-between gap-4 border-b border-border-subtle py-3.5">
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="text-[15px] text-ink">{row.label}</span>
                <span className="text-[13px] text-text-muted">{where ? `${when} · ${where}` : when}</span>
              </div>
              <span className={cn("shrink-0 text-[15px] font-medium tabular-nums", spent ? "text-ink" : "text-success-ink")}>
                {spent ? row.credits.replace("-", "−") : `+${row.credits}`}
              </span>
            </li>
          );
        })}
      </ul>
      {next !== null && (
        <button type="button" className={cn(buttonSecondary, "self-start")} disabled={busy} onClick={() => void more()}>
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

function Section({ title, caption, children }: { title: string; caption: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-[17px] font-semibold leading-6 text-ink">{title}</h2>
        <p className="m-0 text-sm text-text-secondary">{caption}</p>
      </div>
      {children}
    </section>
  );
}

/** The one warning the page can show: the balance is running low. */
function Warning({ title, text }: { title: string; text: string }) {
  return (
    <div role="status" className="flex items-start gap-3.5 rounded-xl bg-warning-tint px-4 py-3.5 text-warning-ink">
      <span className="flex size-9 shrink-0 items-center justify-center"><InfoIcon size={18} /></span>
      <div className="flex flex-col gap-0.5">
        <span className="text-[15px] font-medium">{title}</span>
        <span className="text-sm">{text}</span>
      </div>
    </div>
  );
}

function Bar({ share, tone, thin = false }: { share: number; tone: "ink" | "warning"; thin?: boolean }) {
  return (
    <div className={cn("w-full overflow-hidden rounded-pill bg-surface-sunk", thin ? "h-1.5" : "h-2")}>
      <div className={cn("h-full rounded-pill", tone === "warning" ? "bg-warning-ink" : "bg-ink")}
           style={{ width: `${Math.round(share * 1000) / 10}%` }} />
    </div>
  );
}
