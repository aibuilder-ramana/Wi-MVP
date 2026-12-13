"use client";
// The public expert sign-in config (V00 helper), read once per page load.
// The guard and the entry screens need it before there is a session.
import { useEffect, useState } from "react";
import { getExpertSigninConfig, type ExpertSigninConfig } from "@/lib/api/expert-signin";

const OFF: ExpertSigninConfig = { onboarding_v2: false, signin_available: false };
let cached: Promise<ExpertSigninConfig> | null = null;

function load(): Promise<ExpertSigninConfig> {
  if (!cached) {
    cached = getExpertSigninConfig().catch((error: unknown) => {
      cached = null;
      throw error;
    });
  }
  return cached;
}

/** null while loading; the off config if the endpoint fails (the old flow stays). */
export function useSigninConfig(): ExpertSigninConfig | null {
  const [config, setConfig] = useState<ExpertSigninConfig | null>(null);
  useEffect(() => {
    let active = true;
    load()
      .then((value) => active && setConfig(value))
      .catch(() => active && setConfig(OFF));
    return () => {
      active = false;
    };
  }, []);
  return config;
}
