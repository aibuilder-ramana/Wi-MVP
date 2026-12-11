"use client";
// The account: name and number, the time zone Wi reads "4pm" in, and
// deleting the account (confirmed with a code sent on WhatsApp).
import { useEffect, useState } from "react";
import { Spinner } from "@/components/ui";
import { ApiError, apiJson } from "@/lib/api/client";
import { getMe, updateMe, type WiMe } from "@/lib/api/wi";
import { Card, WiPage, buttonDanger, buttonPrimary, buttonSecondary } from "@/components/wi/parts";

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
    <WiPage title="Settings">
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}
      {!me && !error && <Spinner size={24} className="text-brand-blue" />}
      {me && (
        <>
          <Card>
            <h2 className="m-0 text-base font-semibold">You</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="flex flex-col gap-1">
                <span className="label text-ink">Name</span>
                <span className="body text-text-secondary">{me.name || "Not set"}</span>
              </div>
              <div className="flex flex-col gap-1">
                <span className="label text-ink">WhatsApp number</span>
                <span className="body text-text-secondary">{me.phone_number || "Not linked"}</span>
              </div>
            </div>
          </Card>

          <Card>
            <label htmlFor="tz" className="m-0 text-base font-semibold">
              Time zone
            </label>
            <p className="caption m-0 text-text-secondary">Wi uses it to read times like &quot;tomorrow at 4pm&quot; and to send reminders.</p>
            <div className="flex flex-wrap gap-2">
              <select
                id="tz"
                value={zone}
                onChange={(e) => {
                  setZone(e.target.value);
                  setSaved(null);
                }}
                className="h-10 min-w-[240px] flex-1 rounded-md border border-border-control bg-surface-card px-3 text-base text-ink"
              >
                {timeZones(me.timezone).map((z) => (
                  <option key={z} value={z}>
                    {z.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
              <button type="button" className={buttonPrimary} disabled={!zone || zone === me.timezone} onClick={() => void saveZone()}>
                Save
              </button>
            </div>
            {saved && (
              <p className="caption m-0 text-success-ink" aria-live="polite">
                {saved}
              </p>
            )}
          </Card>

          <DeleteAccount hasPhone={!!me.phone_number} />
        </>
      )}
    </WiPage>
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
    <Card>
      <h2 className="m-0 text-base font-semibold">Delete my account</h2>
      <p className="caption m-0 text-text-secondary">
        Removes your chats, what Wi remembers and your connections. This can&apos;t be undone.
      </p>
      {step === "code" || (step === "busy" && code) ? (
        <div className="flex flex-wrap gap-2">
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
            className="h-10 w-44 rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue"
          />
          <button type="button" className={buttonDanger} disabled={!code.trim() || step === "busy"} onClick={() => void confirm()}>
            Delete for good
          </button>
          <button type="button" className={buttonSecondary} onClick={() => setStep("idle")}>
            Cancel
          </button>
        </div>
      ) : (
        <button type="button" className={`${buttonDanger} self-start`} disabled={!hasPhone || step === "busy"} onClick={() => void sendCode()}>
          {step === "busy" ? "Sending a code…" : "Delete account"}
        </button>
      )}
      {step === "code" && <p className="caption m-0 text-text-secondary">We sent a code to your WhatsApp.</p>}
      {message && (
        <p className="caption m-0 text-danger-text" role="alert">
          {message}
        </p>
      )}
    </Card>
  );
}
