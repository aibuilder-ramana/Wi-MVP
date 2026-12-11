"use client";
// What Wi can read and act on: Google (Gmail and Calendar) and LinkedIn are
// real connections (/api/workspace); the rest are shown as coming soon.
import { useEffect, useState, type FormEvent } from "react";
import { CalendarIcon, LinkIcon, MailIcon, MessageCircleIcon, LockIcon, Spinner } from "@/components/ui";
import { ApiError, apiJson } from "@/lib/api/client";
import { disconnectGoogle, disconnectLinkedin, getWorkspace, type WiWorkspace } from "@/lib/api/wi";
import {
  Card,
  IconBox,
  SectionLabel,
  StatusPill,
  WiPage,
  buttonPrimary,
  buttonSecondary,
} from "@/components/wi/parts";

const SOON = [
  { name: "Microsoft Outlook", what: "Email and calendar", Icon: MailIcon },
  { name: "Notion", what: "Notes and docs", Icon: LinkIcon },
  { name: "Slack", what: "Work messages", Icon: MessageCircleIcon },
];

export default function Connectors() {
  const [workspace, setWorkspace] = useState<WiWorkspace | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [linkedinUrl, setLinkedinUrl] = useState("");

  useEffect(() => {
    getWorkspace().then(setWorkspace, (e) => setError(e instanceof ApiError ? e.message : "Couldn't load your connectors."));
  }, []);

  const run = async (key: string, action: () => Promise<WiWorkspace>) => {
    setBusy(key);
    setError(null);
    try {
      setWorkspace(await action());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work. Please try again.");
    } finally {
      setBusy(null);
    }
  };

  const google = workspace?.connectors.find((c) => c.key === "google");
  const linkedin = workspace?.connectors.find((c) => c.key === "linkedin");

  const connectLinkedin = (event: FormEvent) => {
    event.preventDefault();
    if (!linkedinUrl.trim()) return;
    void run("linkedin", () => apiJson<WiWorkspace>("/api/connectors/linkedin/connect", "POST", { linkedin_url: linkedinUrl.trim() }));
  };

  return (
    <WiPage title="Connectors" intro="What Wi can read and act on for you. Disconnect any of them at any time.">
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}
      {!workspace && !error && <Spinner size={24} className="text-brand-blue" />}

      {workspace && (
        <>
          <section className="flex flex-col gap-3">
            <SectionLabel>GOOGLE</SectionLabel>
            <Card highlight={google?.connected}>
              <div className="flex flex-wrap items-center gap-4">
                <IconBox>
                  <CalendarIcon size={22} />
                </IconBox>
                <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                  <span className="text-base font-semibold">{google?.connected ? google.google_email : "Gmail and Calendar"}</span>
                  <span className="caption text-text-secondary">
                    {google?.connected ? "Gmail and Calendar" : "Let Wi read your email and manage your calendar."}
                  </span>
                </div>
                <StatusPill status={google?.connected ? "connected" : "off"} />
                {google?.connected ? (
                  <button
                    type="button"
                    className={buttonSecondary}
                    disabled={busy === "google"}
                    onClick={() => void run("google", disconnectGoogle)}
                  >
                    {busy === "google" ? "Disconnecting…" : "Disconnect"}
                  </button>
                ) : (
                  <a className={buttonPrimary} href="/connect/google">
                    Connect Google
                  </a>
                )}
              </div>
            </Card>
          </section>

          <section className="flex flex-col gap-3">
            <SectionLabel>ABOUT YOU</SectionLabel>
            <Card highlight={linkedin?.connected}>
              <div className="flex flex-wrap items-center gap-4">
                <IconBox>
                  <LinkIcon size={22} />
                </IconBox>
                <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                  <span className="text-base font-semibold">LinkedIn</span>
                  <span className="caption break-all text-text-secondary">
                    {linkedin?.connected ? linkedin.linkedin_url : "Your public profile, so Wi knows your work."}
                  </span>
                </div>
                <StatusPill status={linkedin?.connected ? "connected" : "off"} />
                {linkedin?.connected && (
                  <button
                    type="button"
                    className={buttonSecondary}
                    disabled={busy === "linkedin"}
                    onClick={() => void run("linkedin", disconnectLinkedin)}
                  >
                    {busy === "linkedin" ? "Removing…" : "Remove"}
                  </button>
                )}
              </div>
              {!linkedin?.connected && (
                <form onSubmit={connectLinkedin} className="flex flex-wrap gap-2">
                  <label htmlFor="linkedin-url" className="sr-only">
                    LinkedIn profile link
                  </label>
                  <input
                    id="linkedin-url"
                    type="url"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    placeholder="linkedin.com/in/your-name"
                    className="h-10 min-w-[220px] flex-1 rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue"
                  />
                  <button type="submit" className={buttonPrimary} disabled={!linkedinUrl.trim() || busy === "linkedin"}>
                    {busy === "linkedin" ? "Adding…" : "Add"}
                  </button>
                </form>
              )}
            </Card>
          </section>

          <section className="flex flex-col gap-3">
            <SectionLabel>MORE CONNECTORS</SectionLabel>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <Card>
                <div className="flex items-center gap-3">
                  <IconBox>
                    <MessageCircleIcon size={22} />
                  </IconBox>
                  <div className="flex flex-col">
                    <span className="text-[15px] font-semibold">Swiggy</span>
                    <span className="caption text-text-secondary">Ask Wi to order food and it connects Swiggy</span>
                  </div>
                </div>
              </Card>
              {SOON.map(({ name, what, Icon }) => (
                <Card key={name}>
                  <div className="flex items-center gap-3">
                    <IconBox>
                      <Icon size={22} />
                    </IconBox>
                    <div className="flex flex-col">
                      <span className="text-[15px] font-semibold">{name}</span>
                      <span className="caption text-text-secondary">{what}</span>
                    </div>
                  </div>
                  <span className="self-start">
                    <StatusPill status="soon" />
                  </span>
                </Card>
              ))}
            </div>
          </section>

          <div className="flex items-start gap-3 rounded-xl border border-border-info bg-tint-blue-soft px-4 py-4">
            <LockIcon size={20} className="mt-0.5 shrink-0 text-brand-blue" />
            <p className="caption m-0 text-ink-strong-blue">
              Wi uses what you connect only to help you. Disconnect at any time and Wi stops reading it.
            </p>
          </div>
        </>
      )}
    </WiPage>
  );
}
