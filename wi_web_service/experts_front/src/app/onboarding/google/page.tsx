"use client";
// Google identity only: name, photo and a verified email. No Calendar, no
// Gmail, no refresh token. The button is a real navigation, not a fetch.
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Avatar,
  Button,
  Callout,
  CheckIcon,
  IconTile,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
  TextField,
  UserIcon,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { connectGoogleUrl, patchExpert } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { refresh, setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";

type Notice = { tone: "info" | "error"; text: string } | null;

export default function Google() {
  const state = useStepGuard("google");
  const progress = progressFor("google", state.expert?.features);
  const router = useRouter();
  const [first, setFirst] = useState<string | null>(null);
  const [last, setLast] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState<Notice>(null);
  const handledQuery = useRef(false);

  useEffect(() => {
    if (handledQuery.current) return;
    handledQuery.current = true;
    const result = new URLSearchParams(window.location.search).get("google");
    if (result === "connected") {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reading the OAuth result from the URL once, on mount
      setNotice({ tone: "info", text: "Google connected." });
      void refresh();
    } else if (result === "failed") {
      setNotice({ tone: "error", text: "Google didn't connect. Please try again." });
    } else if (result === "taken") {
      setNotice({ tone: "error", text: "That Google account is already used by another Wi expert." });
    }
  }, []);

  const expert = state.expert;
  const identity = expert?.identity ?? null;
  const firstName = first ?? identity?.first_name ?? "";
  const lastName = last ?? identity?.last_name ?? "";
  const nameOk = firstName.trim().length > 0;

  async function saveName() {
    if (!expert) return;
    setBusy(true);
    setError("");
    try {
      const updated = await patchExpert({
        identity: { first_name: firstName.trim(), last_name: lastName.trim() || null },
      });
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (identity) {
    return (
      <Screen
        header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
        footer={
          <Button disabled={!nameOk || busy} busy={busy} hint={!nameOk ? "Enter your first name" : undefined} onClick={() => void saveName()}>
            Continue
          </Button>
        }
      >
        <div className="flex flex-col gap-3.5">
          <p className="caption m-0 flex items-center gap-1.5 font-semibold text-success-ink">
            <CheckIcon size={16} /> Google connected · {identity.email}
          </p>
          <ScreenTitle title="What's your name?" intro="We took this from Google. Edit it if needed." />
        </div>
        <Avatar name={`${firstName} ${lastName}`} src={identity.avatar_url ?? undefined} size="lg" />
        <TextField
          label="First name"
          autoComplete="given-name"
          value={firstName}
          maxLength={60}
          onChange={(e) => setFirst(e.target.value)}
        />
        <TextField
          label="Last name"
          autoComplete="family-name"
          value={lastName}
          maxLength={60}
          onChange={(e) => setLast(e.target.value)}
        />
        {notice && <Callout variant={notice.tone === "error" ? "consent" : "info"}>{notice.text}</Callout>}
        {error && <Callout variant="consent">{error}</Callout>}
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={<Button onClick={() => window.location.assign(connectGoogleUrl())}>Continue with Google</Button>}
    >
      <ScreenTitle
        title="Connect your Google account"
        intro="We use it to set up your profile with your name and a verified email."
      />
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        <li className="flex items-center gap-3">
          <IconTile>
            <UserIcon />
          </IconTile>
          <span className="flex flex-col gap-0.5">
            <span className="label text-ink">Name, photo and email</span>
            <span className="caption text-text-secondary">To set up your profile</span>
          </span>
        </li>
      </ul>
      {notice && <Callout variant={notice.tone === "error" ? "consent" : "info"}>{notice.text}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "name_locked") return "Your name is locked after verification.";
    return error.message;
  }
  return "We couldn't save your name. Try again.";
}
