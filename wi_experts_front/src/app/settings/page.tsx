"use client";
// The expert's Settings (00-producto §5.11): a placeholder until fees, ID checks and
// certificates are built.
import { InfoCard, SettingsIcon } from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";

export default function Settings() {
  return (
    <AppShell title="Settings" active="settings" expertOnly>
      <InfoCard icon={<SettingsIcon />}>
        Soon you&apos;ll manage here your consultation fees, the ID checks still missing, and the certificates you sent
        and their status.
      </InfoCard>
    </AppShell>
  );
}
