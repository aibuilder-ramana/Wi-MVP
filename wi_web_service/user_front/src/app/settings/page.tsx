"use client";
// Settings > Profile: name and number, the time zone Wi reads "4pm" in, and
// deleting the account (confirmed with a code sent on WhatsApp). In the settings
// screen (SettingsShell.tsx) next to Usage & credits.
import { useEffect, useState } from "react";
import { Spinner } from "@/components/ui";
import { ApiError, apiJson } from "@/lib/api/client";
import { getMe, updateMe, type WiMe } from "@/lib/api/wi";
import { Row, SectionLabel, buttonDanger, buttonSecondary } from "@/components/wi/parts";
import { SettingsHeader } from "@/components/wi/SettingsShell";

function timeZones(current: string | null): string[] {
  const all = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  return current && !all.includes(current) ? [current, ...all] : all;
}

export default function Settings() {
  const [me, setMe] = useState<WiMe | null>(null);
  const [zone, setZone] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getMe().then(
      (m) => {
        setMe(m);
        setZone(m.timezone ?? "");
      },
      (e) => setError(e instanceof ApiError ? e.message : "Couldn't load your settings."),
    );
  }, []);

  const saveZone = async () => {
    setSaved(null);
    setError(null);
    try {
      const m = await updateMe({ timezone: zone });
      setMe(m);
      setSaved("Saved. Wi now reads times in this time zone.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save. Please try again.");
    }
  };

  return (
    <>
      <SettingsHeader title="Profile" subtitle="Your name, WhatsApp number and time zone" />
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}
      {!me && !error && <Spinner size={24} className="text-brand-blue" />}
      {me && (
        <>
          <section className="flex flex-col">
            <SectionLabel>Your details</SectionLabel>
            <div className="pt-2">
              <Row label="Name">{me.name || "Not set"}</Row>
              <Row label="WhatsApp">
                {me.phone_number || "Not linked"}
                {!me.phone_number && <span className="caption text-text-muted">Add it in Channels for reminders.</span>}
              </Row>
              <Row
                label={<label htmlFor="tz">Time zone</label>}
                action={
                  <button type="button" className={buttonSecondary} disabled={!zone || zone === me.timezone} onClick={() => void saveZone()}>
                    Save
                  </button>
                }
              >
                <select
                  id="tz"
                  value={zone}
                  onChange={(e) => {
                    setZone(e.target.value);
                    setSaved(null);
                  }}
                  className="h-11 w-full max-w-[280px] rounded-md border border-border-control bg-surface-card px-2.5 text-base text-ink sm:h-9 sm:text-sm"
                >
                  {timeZones(me.timezone).map((z) => (
                    <option key={z} value={z}>
                      {z.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
                <span className="caption pt-1 text-text-muted">Wi reads times like &quot;tomorrow at 4pm&quot; in this zone.</span>
              </Row>
            </div>
            {saved && (
              <p className="caption m-0 pt-2 text-success-ink" aria-live="polite">
                {saved}
              </p>
            )}
          </section>

          <DeleteAccount hasPhone={!!me.phone_number} />
        </>
      )}
    </>
  );
}

function DeleteAccount({ hasPhone }: { hasPhone: boolean }) {
  const [step, setStep] = useState<"idle" | "code" | "busy">("idle");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const sendCode = async () => {
    setMessage(null);
    setStep("busy");
    try {
      await apiJson("/api/me/delete-code", "POST");
      setStep("code");
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "Couldn't send the code. Please try again.");
      setStep("idle");
    }
  };

  const confirm = async () => {
    setMessage(null);
    setStep("busy");
    // Plain fetch: a wrong code is a 401, which must not sign the user out (lib/api/client.ts).
    const response = await fetch("/api/me", {
      method: "DELETE",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code.trim() }),
    });
    if (response.ok) {
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a wi_web_service page, not part of this app
      window.location.href = "/"; // the main site, outside this app
      return;
    }
    setMessage(response.status === 401 ? "That code is wrong or has expired." : "Couldn't delete your account right now. Please try again.");
    setStep("code");
  };

  return (
    <section className="flex flex-col">
      <SectionLabel>Account</SectionLabel>
      <div className="pt-2">
        <Row
          label="Delete account"
          action={
            step === "code" || (step === "busy" && code) ? undefined : (
              <button type="button" className={buttonDanger} disabled={!hasPhone || step === "busy"} onClick={() => void sendCode()}>
                {step === "busy" ? "Sending a code…" : "Delete account"}
              </button>
            )
          }
        >
          <span className="caption text-text-secondary">Removes your chats, what Wi remembers and your connections. This can&apos;t be undone.</span>
          {(step === "code" || (step === "busy" && code)) && (
            <div className="flex flex-wrap gap-2 pt-2">
              <label htmlFor="delete-code" className="sr-only">
                Code sent on WhatsApp
              </label>
              <input
                id="delete-code"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="Code from WhatsApp"
                className="h-11 w-44 rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue sm:h-9 sm:text-sm"
              />
              <button type="button" className={buttonDanger} disabled={!code.trim() || step === "busy"} onClick={() => void confirm()}>
                Delete for good
              </button>
              <button type="button" className={buttonSecondary} onClick={() => setStep("idle")}>
                Cancel
              </button>
            </div>
          )}
          {step === "code" && <span className="caption pt-1 text-text-secondary">We sent a code to your WhatsApp.</span>}
          {message && (
            <span className="caption pt-1 text-danger-text" role="alert">
              {message}
            </span>
          )}
        </Row>
      </div>
    </section>
  );
}
