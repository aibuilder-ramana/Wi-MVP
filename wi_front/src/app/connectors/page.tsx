"use client";
// What Wi can read and act on: Google (Gmail and Calendar) and LinkedIn are
// real connections (/api/workspace); the rest are shown as coming soon.
import { useEffect, useState, type FormEvent } from "react";
import { CalendarIcon, LinkIcon, MailIcon, MessageCircleIcon, LockIcon, Spinner } from "@/components/ui";
import { ApiError, apiJson } from "@/lib/api/client";
import {
  disconnectGoogleAccount,
  disconnectLinkedin,
  getGoogleAccounts,
  getWorkspace,
  makeGooglePrimary,
  type WiGoogleAccount,
  type WiWorkspace,
} from "@/lib/api/wi";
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

function GoogleAccountRow({ account, busy, onPrimary, onDisconnect }: {
  account: WiGoogleAccount;
  busy: boolean;
  onPrimary: () => void;
  onDisconnect: () => void;
}) {
  const what =
    account.status === "sign_in_only"
      ? "Your sign-in. Connect it to let Wi read its Gmail and Calendar."
      : account.status === "reconnect"
        ? "Google asks you to connect it again."
        : account.access.length
          ? account.access.join(" and ")
          : "Connected";
  return (
    <div className="flex flex-wrap items-center gap-3 border-t border-border-subtle pt-3 first:border-t-0 first:pt-0">
      <div className="flex min-w-[200px] flex-1 flex-col gap-0.5">
        <span className="flex flex-wrap items-center gap-2 text-[15px] font-semibold">
          {account.email}
          {account.primary && <span className="tag rounded-pill bg-tint-blue px-2 py-0.5 text-text-chip">Primary</span>}
        </span>
        <span className="caption text-text-secondary">{what}</span>
      </div>
      {account.status === "sign_in_only" || account.status === "reconnect" ? (
        <a className={buttonPrimary} href="/connect/google">
          Connect
        </a>
      ) : null}
      {account.id && !account.primary && account.status === "connected" && (
        <button type="button" className={buttonSecondary} disabled={busy} onClick={onPrimary}>
          Make primary
        </button>
      )}
      {account.id && account.status !== "sign_in_only" && (
        <button type="button" className={buttonSecondary} disabled={busy} onClick={onDisconnect}>
          Disconnect
        </button>
      )}
    </div>
  );
}

export default function Connectors() {
  const [workspace, setWorkspace] = useState<WiWorkspace | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [googleAccounts, setGoogleAccounts] = useState<WiGoogleAccount[]>([]);

  useEffect(() => {
    getWorkspace().then(setWorkspace, (e) => setError(e instanceof ApiError ? e.message : "Couldn't load your connectors."));
    getGoogleAccounts().then(setGoogleAccounts, () => {});
  }, []);

  const runGoogle = async (key: string, action: () => Promise<WiGoogleAccount[]>) => {
    setBusy(key);
    setError(null);
    try {
      setGoogleAccounts(await action());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work. Please try again.");
    } finally {
      setBusy(null);
    }
  };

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

  const googleOn = googleAccounts.some((a) => a.status === "connected");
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
            <Card highlight={googleOn}>
              <div className="flex flex-wrap items-center gap-4">
                <IconBox>
                  <CalendarIcon size={22} />
                </IconBox>
                <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                  <span className="text-base font-semibold">Google accounts</span>
                  <span className="caption text-text-secondary">
                    Your primary account is the one you sign in with. Add more so Wi can read their Gmail and Calendar too.
                  </span>
                </div>
                <StatusPill status={googleOn ? "connected" : "off"} />
              </div>
              {googleAccounts.length > 0 && (
                <div className="flex flex-col gap-3 rounded-md border border-border-subtle p-3">
                  {googleAccounts.map((account) => (
                    <GoogleAccountRow
                      key={account.id ?? "primary"}
                      account={account}
                      busy={busy !== null}
                      onPrimary={() => account.id && void runGoogle(`primary:${account.id}`, () => makeGooglePrimary(account.id!))}
                      onDisconnect={() => account.id && void runGoogle(`off:${account.id}`, () => disconnectGoogleAccount(account.id!))}
                    />
                  ))}
                </div>
              )}
              <a className={`${googleAccounts.length ? buttonSecondary : buttonPrimary} self-start`} href="/connect/google">
                {googleAccounts.length ? "Add another Google account" : "Connect Google"}
              </a>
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
