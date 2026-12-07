"use client";
// The expert's Twin screen (00-producto §5.9): the global pause switch, which is the same
// state as "Select all chats" in the chat list, and a placeholder for training the twin.
import { useState } from "react";
import { BotIcon, Callout, InfoCard, Switch } from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";
import { ApiError } from "@/lib/api/client";
import { setGlobalTwin } from "@/lib/api/chats";
import { setSessionTwin, useSession } from "@/lib/chats/session";

export default function Twin() {
  const session = useSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const enabled = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;

  async function toggle(next: boolean) {
    setBusy(true);
    setError("");
    try {
      const result = await setGlobalTwin(next);
      setSessionTwin(result.twin);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't change that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell title="Twin" active="twin" expertOnly>
      <Switch label="AI twin answers in all my chats" checked={enabled} disabled={busy} onChange={(next) => void toggle(next)} />
      {error && <Callout variant="consent">{error}</Callout>}
      <InfoCard icon={<BotIcon />}>
        Soon you&apos;ll train and set up your AI twin here: what it knows, how it talks, and what it should never answer.
      </InfoCard>
    </AppShell>
  );
}
