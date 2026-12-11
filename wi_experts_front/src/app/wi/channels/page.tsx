"use client";
// Where the user talks to Wi: WhatsApp and this website share one
// conversation; Claude and ChatGPT reach Wi through its connector (/mcp).
import { useEffect, useState } from "react";
import { CheckIcon, LinkIcon, MessageCircleIcon, MonitorIcon, SmartphoneIcon, SparkleIcon } from "@/components/ui";
import { getWorkspace, type WiWorkspace } from "@/lib/api/wi";
import { Card, IconBox, StatusPill, WiPage, buttonSecondary } from "@/components/wi/parts";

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
    <WiPage title="Channels" intro="Where you talk to Wi. It's one Wi everywhere - the same memory and the same list of things waiting on you.">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card highlight={!!workspace?.phone_number}>
          <div className="flex items-center gap-3">
            <IconBox>
              <MessageCircleIcon size={22} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-base font-semibold">WhatsApp</span>
              <span className="caption text-text-secondary">{masked(workspace?.phone_number ?? null)}</span>
            </div>
            <StatusPill status={workspace?.phone_number ? "connected" : "off"} />
          </div>
          <p className="caption m-0 text-text-secondary">
            Your WhatsApp chat and this website are one conversation. Start on one, finish on the other.
          </p>
          {wiNumber && (
            <a className={`${buttonSecondary} self-start`} href={`https://wa.me/${wiNumber}`} target="_blank" rel="noopener noreferrer">
              Open WhatsApp
            </a>
          )}
        </Card>

        <Card highlight>
          <div className="flex items-center gap-3">
            <IconBox>
              <MonitorIcon size={22} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-base font-semibold">Wi on the web</span>
              <span className="caption text-text-secondary">This website</span>
            </div>
            <StatusPill status="active" />
          </div>
          <p className="caption m-0 text-text-secondary">Best for long answers, drafts and plans you want to read on a big screen.</p>
        </Card>

        <Card>
          <div className="flex items-center gap-3">
            <IconBox>
              <SparkleIcon size={22} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-base font-semibold">Claude</span>
              <span className="caption text-text-secondary">Connector</span>
            </div>
          </div>
          <p className="caption m-0 text-text-secondary">
            In Claude, open Settings, then Connectors, add a custom connector with this address and sign in with Wi.
          </p>
          {connector && <CopyAddress address={connector} />}
        </Card>

        <Card>
          <div className="flex items-center gap-3">
            <IconBox>
              <LinkIcon size={22} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-base font-semibold">ChatGPT</span>
              <span className="caption text-text-secondary">App</span>
            </div>
          </div>
          <p className="caption m-0 text-text-secondary">Add Wi to ChatGPT with the same address, then sign in with Wi.</p>
          {connector && <CopyAddress address={connector} />}
        </Card>

        <Card>
          <div className="flex items-center gap-3">
            <IconBox>
              <SmartphoneIcon size={22} />
            </IconBox>
            <div className="flex flex-1 flex-col">
              <span className="text-base font-semibold">Wi app</span>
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
