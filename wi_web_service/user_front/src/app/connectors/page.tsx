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
    <WiPage intro="What Wi can read and act on for you. Disconnect any of them at any time.">
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}
      {!workspace && !error && <Spinner size={24} className="text-brand-blue" />}

      {workspace && (
        <>
          <section className="flex flex-col gap-3">
            <SectionLabel>Google</SectionLabel>
            <Card highlight={google?.connected}>
              <div className="flex flex-wrap items-center gap-4">
                <IconBox>
                  <CalendarIcon size={15} />
                </IconBox>
                <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                  <span className="text-[13px] font-semibold leading-[18px]">{google?.google_email ?? "Gmail and Calendar"}</span>
                  <span className="caption text-text-secondary">
                    {google?.connected
                      ? google.google_permissions?.length
                        ? "Wi can " + google.google_permissions.join(", ") + "."
                        : "No Gmail or Calendar permissions enabled."
                      : google?.google_email ? "Reconnect to restore access." : "Connect one Google account."}
                  </span>
                  {google?.delayed_google_sync?.length ? (
                    <span className="caption text-text-secondary" role="status">
                      {google.delayed_google_sync.join(" and ")} sync is delayed. Wi will retry automatically.
                    </span>
                  ) : null}
                </div>
                <StatusPill status={google?.connected ? "connected" : "off"} />
                {google?.google_email && (
                  <button
                    type="button"
                    className={buttonSecondary}
                    disabled={busy === "google"}
                    onClick={() => void run("google", disconnectGoogle)}
                  >
                    {busy === "google" ? "Disconnecting…" : "Disconnect"}
                  </button>
                )}
                <a className={google?.connected ? buttonSecondary : buttonPrimary} href="/connect/google">
                  {google?.connected ? "Manage access" : google?.google_email ? "Reconnect" : "Connect Google"}
                </a>
              </div>
            </Card>
          </section>

          <section className="flex flex-col gap-3">
            <SectionLabel>About you</SectionLabel>
            <Card highlight={linkedin?.connected}>
              <div className="flex flex-wrap items-center gap-4">
                <IconBox>
                  <LinkIcon size={15} />
                </IconBox>
                <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                  <span className="text-[13px] font-semibold leading-[18px]">LinkedIn</span>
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
                    className="h-11 min-w-[220px] flex-1 rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue sm:h-9 sm:text-sm"
                  />
                  <button type="submit" className={buttonPrimary} disabled={!linkedinUrl.trim() || busy === "linkedin"}>
                    {busy === "linkedin" ? "Adding…" : "Add"}
                  </button>
                </form>
              )}
            </Card>
          </section>

          <section className="flex flex-col gap-3">
            <SectionLabel>More connectors</SectionLabel>
            <div className="grid grid-cols-1 gap-3">
              {SOON.map(({ name, what, Icon }) => (
                <Card key={name}>
                  <div className="flex items-center gap-2.5">
                    <IconBox>
                      <Icon size={15} />
                    </IconBox>
                    <div className="flex flex-1 flex-col">
                      <span className="text-[13px] font-semibold leading-[18px]">{name}</span>
                      <span className="caption text-text-muted">{what}</span>
                    </div>
                    <StatusPill status="soon" />
                  </div>
                </Card>
              ))}
            </div>
          </section>

          <div className="flex items-start gap-2.5 rounded-xl border border-border-subtle bg-surface-page px-4 py-3">
            <LockIcon size={15} className="mt-0.5 shrink-0 text-text-muted" />
            <p className="caption m-0 text-text-secondary">
              Wi uses what you connect only to help you. Disconnect at any time and Wi stops reading it.
            </p>
          </div>
        </>
      )}
    </WiPage>
  );
}
