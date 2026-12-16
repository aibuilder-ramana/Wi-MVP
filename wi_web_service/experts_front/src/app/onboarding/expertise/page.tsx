"use client";
// D42: right after the LinkedIn or résumé (v2 has no About you). The expert names their main expertise
// (one to five short items); the headline is written from it.
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Callout, ChipField, Screen, ScreenHeader, ScreenTitle, Spinner } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { setMainExpertise } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";

export default function MainExpertise() {
  const state = useStepGuard("expertise");
  const progress = progressFor("expertise", state.expert?.features);
  const router = useRouter();
  const [draft, setDraft] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const expert = state.expert;
    if (expert && !expert.features?.onboarding_v2) router.replace(pathFor(expert));
  }, [state.expert, router]);

  if (state.status === "loading" || !state.expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  const items = draft ?? state.expert.about_you?.main_expertise ?? [];

  async function save() {
    if (items.length === 0) return;
    setBusy(true);
    setError("");
    try {
      const updated = await setMainExpertise(items);
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't save it. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={
        <Button disabled={items.length === 0 || busy} busy={busy} hint={items.length === 0 ? "Add at least one" : undefined} onClick={() => void save()}>
          Continue
        </Button>
      }
    >
      <ScreenTitle
        title="What's your main expertise?"
        intro="One word is enough. You can add two, three or more."
      />
      <ChipField
        label="Your main expertise"
        values={items}
        onChange={setDraft}
        placeholder="Add your main expertise"
      />
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}
