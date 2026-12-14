"use client";
// Where the user talks to Wi: WhatsApp and this website share one
// conversation; Claude and ChatGPT reach Wi through its connector (/mcp).
import { useEffect, useState } from "react";
import { CheckIcon, LinkIcon, MessageCircleIcon, MonitorIcon, SmartphoneIcon, SparkleIcon } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { getWorkspace, sendWhatsappCode, verifyWhatsappCode, type WiWorkspace } from "@/lib/api/wi";
import { Card, IconBox, StatusPill, WiPage, buttonPrimary, buttonSecondary } from "@/components/wi/parts";

function masked(phone: string | null): string {
  const digits = (phone ?? "").replace(/\D/g, "");
  if (digits.length < 6) return phone ?? "";
  const country = digits.length > 10 ? `+${digits.slice(0, -10)} ` : "";
  return `${country}${digits.slice(-10, -8)}••• ••${digits.slice(-3)}`;
}

function CopyAddress({ address }: { address: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <code className="caption rounded-md border border-border-subtle bg-surface-page px-3 py-2 text-ink">{address}</code>
      <button
        type="button"
        className={buttonSecondary}
        onClick={async () => {
          await navigator.clipboard.writeText(address);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 2000);
        }}
      >
        {copied ? (
          <span className="inline-flex items-center gap-1">
            <CheckIcon size={16} /> Copied
          </span>
        ) : (
          "Copy"
        )}
      </button>
    </div>
  );
}

const inputClass =
  "h-11 rounded-md border border-border-control bg-surface-card px-3 text-base text-ink outline-none focus:border-brand-blue sm:h-9 sm:text-sm";

/** Adds a WhatsApp number to this account: a code on WhatsApp, then the code here. */
function RegisterWhatsapp({ onDone }: { onDone: () => void }) {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"phone" | "code">("phone");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (step === "phone") {
          void run(async () => {
            await sendWhatsappCode(phone);
            setStep("code");
          });
        } else {
          void run(async () => {
            await verifyWhatsappCode(phone, code);
            onDone();
          });
        }
      }}
    >
      {step === "phone" ? (
        <>
          <label htmlFor="wa-number" className="caption font-semibold text-ink">
            Your WhatsApp number
          </label>
          <div className="flex flex-wrap gap-2">
            <input id="wa-number" type="tel" autoComplete="tel" placeholder="+91 98765 43210" value={phone}
                   onChange={(e) => setPhone(e.target.value)} className={`${inputClass} min-w-0 flex-1`} />
            <button type="submit" disabled={busy || phone.replace(/\D/g, "").length < 8} className={buttonPrimary}>
              Send code
            </button>
          </div>
        </>
      ) : (
        <>
          <label htmlFor="wa-code" className="caption font-semibold text-ink">
            The code Wi sent you on WhatsApp
          </label>
          <div className="flex flex-wrap gap-2">
            <input id="wa-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
                   onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} className={`${inputClass} w-32`} />
            <button type="submit" disabled={busy || code.length < 6} className={buttonPrimary}>
              Confirm
            </button>
            <button type="button" disabled={busy} onClick={() => setStep("phone")} className={buttonSecondary}>
              Change number
            </button>
          </div>
        </>
      )}
      {error && <p className="caption m-0 text-danger-text">{error}</p>}
    </form>
  );
}

export default function Channels() {
  const [workspace, setWorkspace] = useState<WiWorkspace | null>(null);
  const [origin, setOrigin] = useState("");

  useEffect(() => {
    getWorkspace().then(setWorkspace, () => {});
    // Read after mount: the static export has no window at build time.
    const timer = window.setTimeout(() => setOrigin(window.location.origin), 0);
    return () => window.clearTimeout(timer);
  }, []);

  const wiNumber = (workspace?.wi_whatsapp_number ?? "").replace(/\D/g, "");
  const connector = origin ? `${origin}/mcp` : "";

  return (
    <WiPage intro="Where you talk to Wi. It's one Wi everywhere - the same memory and the same list of things waiting on you.">
      <div className="grid grid-cols-1 gap-3">
        <Card highlight={!!workspace?.phone_number}>
          <div className="flex items-center gap-2.5">
            <IconBox>
              <MessageCircleIcon size={15} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-[13px] font-semibold leading-[18px]">WhatsApp</span>
              <span className="caption text-text-secondary">{masked(workspace?.phone_number ?? null)}</span>
            </div>
            <StatusPill status={workspace?.phone_number ? "connected" : "off"} />
          </div>
          {workspace && !workspace.phone_number ? (
            <>
              <p className="caption m-0 text-text-secondary">
                Add your number to get reminders and nudges on WhatsApp, and to chat with Wi there - it&apos;s the same
                conversation as this website. Already use Wi on WhatsApp? Add that number and your chats come together.
              </p>
              <RegisterWhatsapp onDone={() => window.location.reload()} />
            </>
          ) : (
            <p className="caption m-0 text-text-secondary">
              Your WhatsApp chat and this website are one conversation. Start on one, finish on the other.
            </p>
          )}
          {wiNumber && workspace?.phone_number && (
            <a className={`${buttonSecondary} self-start`} href={`https://wa.me/${wiNumber}`} target="_blank" rel="noopener noreferrer">
              Open WhatsApp
            </a>
          )}
        </Card>

        <Card highlight>
          <div className="flex items-center gap-2.5">
            <IconBox>
              <MonitorIcon size={15} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-[13px] font-semibold leading-[18px]">Wi on the web</span>
              <span className="caption text-text-secondary">This website</span>
            </div>
            <StatusPill status="active" />
          </div>
          <p className="caption m-0 text-text-secondary">Best for long answers, drafts and plans you want to read on a big screen.</p>
        </Card>

        <Card>
          <div className="flex items-center gap-2.5">
            <IconBox>
              <SparkleIcon size={15} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-[13px] font-semibold leading-[18px]">Claude</span>
              <span className="caption text-text-secondary">Connector</span>
            </div>
          </div>
          <p className="caption m-0 text-text-secondary">
            In Claude, open Settings, then Connectors, add a custom connector with this address and sign in with Wi.
          </p>
          {connector && <CopyAddress address={connector} />}
        </Card>

        <Card>
          <div className="flex items-center gap-2.5">
            <IconBox>
              <LinkIcon size={15} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-[13px] font-semibold leading-[18px]">ChatGPT</span>
              <span className="caption text-text-secondary">App</span>
            </div>
          </div>
          <p className="caption m-0 text-text-secondary">Add Wi to ChatGPT with the same address, then sign in with Wi.</p>
          {connector && <CopyAddress address={connector} />}
        </Card>

        <Card>
          <div className="flex items-center gap-2.5">
            <IconBox>
              <SmartphoneIcon size={15} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-[13px] font-semibold leading-[18px]">Wi app</span>
              <span className="caption text-text-secondary">iPhone and Android</span>
            </div>
            <StatusPill status="soon" />
          </div>
          <p className="caption m-0 text-text-secondary">Notifications and voice, right on your phone.</p>
        </Card>
      </div>
    </WiPage>
  );
}
