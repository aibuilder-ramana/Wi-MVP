"use client";
// The expert's Settings: "Finish your setup" and "Notifications" (moved from Profile,
// owner 2026-12-19), the legal texts and sign out. V2 (D42). Old flow:
// the placeholder until fees, ID checks and certificates are built.
import { useState } from "react";
import { AppShell } from "@/components/app/AppShell";
import { NotificationsPanel, SetupPanel } from "@/components/app/ExpertDashboard";
import { Button, Callout, InfoCard, LockIcon, NavRow, SettingsIcon, ShieldIcon } from "@/components/ui";
import { logout } from "@/lib/api/expert";
import { reset, useExpert } from "@/lib/expert/store";

export default function Settings() {
  const expert = useExpert().expert;
  const v2 = Boolean(expert?.features.onboarding_v2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await logout();
      reset();
      // Signed out: back to the Wi app (another app: a full load).
      window.location.replace("/");
    } catch {
      setError("We couldn't sign you out. Try again.");
      setBusy(false);
    }
  }

  return (
    <AppShell title="Settings" active="settings" expertOnly>
      {/* Moved here from the Profile tab (owner, 2026-12-19). */}
      {expert && <SetupPanel expert={expert} />}
      <NotificationsPanel />
      {/* Terms and privacy belong here (owner, 2026-12-18), for every expert. */}
      <nav className="flex flex-col gap-3" aria-label="Terms and privacy">
        <NavRow href="/legal/terms" icon={<ShieldIcon />} title="Terms" detail="The rules for using Wi" />
        <NavRow href="/legal/privacy" icon={<LockIcon />} title="Privacy" detail="What we collect and why" />
      </nav>
      {v2 ? (
        <>
          <Button variant="secondary" busy={busy} onClick={() => void signOut()} className="lg:w-auto lg:min-w-[168px] lg:self-start">
            Sign out
          </Button>
          {error && <Callout variant="consent">{error}</Callout>}
        </>
      ) : (
        <InfoCard icon={<SettingsIcon />}>
          Soon you&apos;ll manage here your consultation fees, the ID checks still missing, and the certificates you sent
          and their status.
        </InfoCard>
      )}
    </AppShell>
  );
}
