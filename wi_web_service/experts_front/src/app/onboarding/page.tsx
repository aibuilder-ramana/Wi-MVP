"use client";
// Entry point: with a session, send the expert to the step the server says;
// without one, to the v2 start (Google) or the old phone screen.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Button, Callout, Screen, ScreenHeader, Spinner } from "@/components/ui";
import { pathFor } from "@/lib/expert/routing";
import { refresh, useExpert } from "@/lib/expert/store";
import { toUserAppSignUp } from "@/lib/expert/use-guard";
import { useSigninConfig } from "@/lib/expert/use-signin-config";

export default function OnboardingEntry() {
  const router = useRouter();
  const state = useExpert();
  const config = useSigninConfig();

  useEffect(() => {
    if (!config) return;
    if (config.onboarding_v3 && (state.status === "signed_out" || state.status === "no_expert")) {
      toUserAppSignUp();
      return;
    }
    if (state.status === "signed_out") {
      router.replace(config.onboarding_v2 ? "/onboarding/start" : "/onboarding/phone");
    }
    if (state.status === "no_expert") router.replace("/onboarding/start");
    if (state.status === "ready" && state.expert) router.replace(pathFor(state.expert));
  }, [config, state.status, state.expert, router]);

  return (
    <Screen header={<ScreenHeader label="Join Wi as an expert" />}>
      <div className="flex flex-1 flex-col items-center justify-center gap-4">
        {state.status === "error" ? (
          <>
            <Callout variant="consent">{state.error ?? "Something went wrong."}</Callout>
            <Button onClick={() => void refresh()}>Try again</Button>
          </>
        ) : (
          <Spinner size={24} className="text-brand-blue" />
        )}
      </div>
    </Screen>
  );
}
