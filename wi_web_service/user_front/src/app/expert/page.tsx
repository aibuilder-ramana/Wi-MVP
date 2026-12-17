"use client";
// /expert (owner, 2026-12-17): the one address for becoming an expert. It works
// out where you are and shows only that, once:
//   a finished expert              -> the expert app's dashboard (/experts/me)
//   signed in, sign-up started     -> the step you stopped at (the server's
//                                     next_action: nothing done is asked again)
//   signed in, not started         -> the first step you still need (Google, or
//                                     straight past it when Gmail is connected)
//   not signed in                  -> your number, with a WhatsApp code
//
// Step 1: verify the mobile number with the 6-digit code Wi
// sends on WhatsApp - the same sign-in as the user app (owner, 2026-12-17:
// "similar to the user, I need an OTP on my mobile which I verify on the
// screen"; components/wi/WhatsAppSignUp.tsx, /auth/otp/request + verify).
// An existing number signs into its own account (a guest's chats come along);
// someone already signed in with a number skips straight on. The steps after
// (Google, profile, expertise, terms) follow in ./steps.tsx.
import { useEffect, useState } from "react";
import { CheckIcon, LockIcon, SmartphoneIcon, Spinner } from "@/components/ui";
import { isMember, useChatter } from "@/components/wi/ChatterContext";
import { WhatsAppGlyph, primary } from "@/components/wi/PhoneField";
import { WhatsAppSignUp } from "@/components/wi/WhatsAppSignUp";
import { Card, Check, ExpertSteps, Hint, Row, StepFrame } from "./steps";

const DASHBOARD = "/experts/me";
const PRIVACY = "https://getwi.app/privacy-policy.html";

type Step = "where" | "phone" | "verified" | "expert";

export default function BecomeAnExpert() {
  const { me } = useChatter();
  const [step, setStep] = useState<Step>("where");
  const [verifiedPhone, setVerifiedPhone] = useState("");

  // Back from Google (?google=ok|denied|failed): the expert steps.
  const [google] = useState<string | null>(() =>
    typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("google"));

  // Where this person is, decided once when we know who they are.
  useEffect(() => {
    if (step !== "where" || me === null) return;
    if (google) window.history.replaceState(null, "", window.location.pathname);
    if (me.is_expert) {
      window.location.replace(DASHBOARD);      // another app: a full load
      return;
    }
    const next: Step = google || (isMember(me) && me.has_whatsapp) ? "expert" : "phone";
    const later = window.setTimeout(() => setStep(next), 0);
    return () => window.clearTimeout(later);
  }, [me, step, google]);

  return (
    <div className="flex min-h-[calc(100dvh-52px)] justify-center px-4 py-8 sm:py-14 lg:px-12 lg:py-16">
      <div className="flex w-full max-w-[460px] flex-col lg:max-w-[880px]">
        {step === "where" && (
          <div className="flex flex-1 items-center justify-center py-20"><Spinner size={22} className="text-text-muted" /></div>
        )}

        {step === "expert" && <ExpertSteps google={google} />}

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
