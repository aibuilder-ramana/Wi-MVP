"use client";
// Expert sign-up, step 1: verify the mobile number with the 6-digit code Wi
// sends on WhatsApp - the same sign-in as the user app (owner, 2026-12-17:
// "similar to the user, I need an OTP on my mobile which I verify on the
// screen"; components/wi/WhatsAppSignUp.tsx, /auth/otp/request + verify).
// An existing number signs into its own account (a guest's chats come along);
// someone already signed in with a number skips straight on. The steps after
// (Google, profile, expertise, terms) follow in ./steps.tsx.
import { useEffect, useState } from "react";
import { CheckIcon, ClockIcon, LockIcon, Logo, SmartphoneIcon, SparkleIcon, UserIcon } from "@/components/ui";
import { isMember, useChatter } from "@/components/wi/ChatterContext";
import { WhatsAppGlyph, primary } from "@/components/wi/PhoneField";
import { WhatsAppSignUp } from "@/components/wi/WhatsAppSignUp";
import { Card, Check, ExpertSteps, Hint, Row, StepFrame } from "./steps";

const DASHBOARD = "/experts/me";
const PRIVACY = "https://getwi.app/privacy-policy.html";

type Step = "welcome" | "phone" | "verified" | "expert";

const go = (path: string) => {
  window.location.assign(path);
};

export default function ExpertSignUp() {
  const { me } = useChatter();
  const [step, setStep] = useState<Step>("welcome");
  const [verifiedPhone, setVerifiedPhone] = useState("");

  // Back from Google (?google=ok|denied|failed): the expert steps.
  const [google] = useState<string | null>(() =>
    typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("google"));
  useEffect(() => {
    if (!google) return;
    window.history.replaceState(null, "", window.location.pathname);
    const later = window.setTimeout(() => setStep("expert"), 0);
    return () => window.clearTimeout(later);
  }, [google]);

  const getStarted = () => {
    if (me?.is_expert) return go(DASHBOARD);
    if (isMember(me) && me?.has_whatsapp) return setStep("expert");   // a user already: no number step
    setStep("phone");
  };

  return (
    <div className="flex min-h-[calc(100dvh-52px)] justify-center px-4 py-8 sm:py-14 lg:px-12 lg:py-16">
      <div className="flex w-full max-w-[460px] flex-col lg:max-w-[880px]">
        {step === "expert" && <ExpertSteps google={google} />}

        {step === "welcome" && (
          <StepFrame step={null} icon={<Logo size={26} />} title="Welcome to the Wi Expert Network"
                     lead="Share what you know with people who need it. We're excited to have you onboard."
                     footer={<button type="button" onClick={getStarted} className={primary}>
                       {me?.is_expert ? "Go to your expert dashboard" : "Get started"}
                     </button>}>
            <Card title="3 simple steps">
              <Row icon={<SmartphoneIcon size={18} />} title="Verify your mobile number" detail="A code on WhatsApp, then your email with Google" />
              <div className="h-px bg-border-subtle" />
              <Row icon={<UserIcon size={18} />} title="Review your public profile" detail="Your name, city and where people can find you" />
              <div className="h-px bg-border-subtle" />
              <Row icon={<SparkleIcon size={18} />} title="Confirm your expertise" detail="We suggest the areas; you keep the right ones" />
            </Card>
            <Hint icon={<ClockIcon size={15} />}>Takes about 3 minutes. You can stop and come back any time.</Hint>
          </StepFrame>
        )}

        {step === "phone" && (
          <StepFrame step="Verify" icon={<SmartphoneIcon size={20} />} title="Your mobile number"
                     lead="We'll send a 6-digit code to it on WhatsApp. If you already use Wi, this signs you in.">
            <WhatsAppSignUp autoFocus onSignedIn={(phone) => {
              setVerifiedPhone(phone);
              setStep("verified");
            }} />
            <Hint icon={<LockIcon size={15} />}>
              Your number stays private and is never shown on your profile. Your notifications come on WhatsApp; stop
              any time. <a href={PRIVACY} target="_blank" rel="noreferrer" className="font-medium text-ink underline underline-offset-2">Privacy Notice</a>
            </Hint>
          </StepFrame>
        )}

        {step === "verified" && (
          <StepFrame step="Verify" icon={<span className="text-success"><CheckIcon size={22} /></span>} title="You're verified"
                     lead="Your number is confirmed, so you can carry on from here."
                     footer={<button type="button" onClick={() => setStep("expert")} className={primary}>Continue</button>}>
            <Card>
              <Row icon={<SmartphoneIcon size={18} />} title="Mobile number verified" detail={verifiedPhone} end={<Check />} />
              <div className="h-px bg-border-subtle" />
              <Row icon={<WhatsAppGlyph size={18} />} title="WhatsApp connected" detail="Notifications are on" end={<Check />} />
            </Card>
          </StepFrame>
        )}
      </div>
    </div>
  );
}
