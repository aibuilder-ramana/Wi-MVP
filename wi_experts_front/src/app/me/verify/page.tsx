"use client";
// Verification, from the server's state:
//   1. real person: id_check consent + a photo of an ID (mock locally;
//      production answers 503 until the method is chosen);
//   2. credentials: the register + number for each expertise that needs one.
// Nothing here is stored in the browser.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AwardIcon,
  Button,
  Callout,
  CheckIcon,
  ClockIcon,
  IconTile,
  IdCardIcon,
  Screen,
  ScreenHeader,
  ScreenTitle,
  SelectableCard,
  Spinner,
  TextField,
  TrustNote,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { acceptConsent, startIdentityCheck, submitCredential, uploadCertificate } from "@/lib/api/expert";
import type { ExpertOut, ExpertiseOut } from "@/lib/api/types";
import { refresh, setExpert } from "@/lib/expert/store";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";
import { CONSENT_VERSIONS } from "@/lib/legal/versions";

const ID_DOCUMENTS: Record<"IN" | "US", { value: string; label: string }[]> = {
  IN: [
    { value: "aadhaar", label: "Aadhaar" },
    { value: "pan", label: "PAN card" },
    { value: "passport", label: "Passport" },
    { value: "driving_licence", label: "Driving licence" },
  ],
  US: [
    { value: "state_id", label: "State ID" },
    { value: "passport", label: "Passport" },
    { value: "driving_licence", label: "Driver's licence" },
  ],
};

export default function Verify() {
  const state = useExpertAreaGuard();
  const router = useRouter();
  const expert = state.expert;
  const v2 = Boolean(expert?.features.onboarding_v2);

  useEffect(() => {
    if (v2) router.replace("/me");
  }, [v2, router]);

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={<ScreenHeader label="Get verified" />}>
        <div className="flex flex-1 items-center justify-center">
          {state.status === "error" ? (
            <div className="flex flex-col items-center gap-3">
              <Callout variant="consent">{state.error ?? "Something went wrong."}</Callout>
              <Button onClick={() => void refresh()}>Try again</Button>
            </div>
          ) : (
            <Spinner size={24} className="text-brand-blue" />
          )}
        </div>
      </Screen>
    );
  }

  if (v2) {
    return (
      <Screen header={<ScreenHeader label="Profile" />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  const identity = expert.identity_check;
  const verified = identity.status === "verified";
  const pending = identity.status === "pending";
  const todo = expert.expertises.filter(
    (item) => item.status !== "not_me" && (item.credential === "missing" || item.credential === "rejected"),
  );

  return (
    <Screen
      header={<ScreenHeader label="Get verified" progress={verified ? 0.7 : 0.1} />}
      footer={<Button href="/me">Back to my Expert area</Button>}
    >
      <ScreenTitle
        title="Get verified"
        intro="Wi only recommends real people. Show us it's you, then send the registrations that apply to your work."
      />

      <IdentitySection expert={expert} verified={verified} pending={pending} />
      <CredentialSection expert={expert} todo={todo} />

      {verified && todo.length === 0 && (
        <div className="mt-4 flex flex-col items-start gap-3">
          <span className="inline-flex size-14 items-center justify-center rounded-full bg-success text-white">
            <CheckIcon size={30} strokeWidth={2.5} />
          </span>
          <h2 className="display m-0 text-ink">You&apos;re verified</h2>
          <p className="body-lg m-0 text-text-secondary">
            Wi knows you&apos;re a real person, and people can book you now.
          </p>
        </div>
      )}

      <TrustNote>Wi keeps the result of each check, never your ID number or the photo.</TrustNote>
    </Screen>
  );
}

function IdentitySection({ expert, verified, pending }: { expert: ExpertOut; verified: boolean; pending: boolean }) {
  const [document, setDocument] = useState(ID_DOCUMENTS[expert.market][0].value);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const consent = expert.consents.find((c) => c.kind === "id_check" && c.revoked_at === null);

  async function allow() {
    setBusy(true);
    setError("");
    try {
      const updated = await acceptConsent("id_check", CONSENT_VERSIONS.id_check);
      setExpert(updated);
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    if (!file) {
      setError("Choose a photo of your ID.");
      return;
    }
    setBusy(true);
    setError("");
    setInfo("");
    try {
      const updated = await startIdentityCheck(document, file);
      setExpert(updated);
      setFile(null);
    } catch (err) {
      if (err instanceof ApiError && err.code === "identity_check_unavailable") {
        setInfo("We'll verify your identity soon. We'll message you on WhatsApp.");
      } else {
        setError(messageOf(err));
      }
    } finally {
      setBusy(false);
    }
  }

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    setFile(e.target.files?.[0] ?? null);
    e.target.value = "";
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="h3 m-0 text-ink">1. It&apos;s really you</h2>
      {expert.identity_check.status === "failed" && (
        <Callout variant="consent">
          {failureText(expert.identity_check.failure)} You have {expert.identity_check.attempts_left} attempt
          {expert.identity_check.attempts_left === 1 ? "" : "s"} left today.
        </Callout>
      )}
      {verified ? (
        <SelectableCard
          state="connected"
          leading={
            <IconTile>
              <IdCardIcon />
            </IconTile>
          }
          title="Verified by Wi"
          detail={expert.identity_check.document ? `Document: ${expert.identity_check.document}` : "Real-person check passed"}
        />
      ) : pending ? (
        <SelectableCard
          leading={
            <IconTile>
              <ClockIcon />
            </IconTile>
          }
          title="We're checking your ID"
          detail="We'll message you on WhatsApp when it's done."
        />
      ) : (
        <>
          {!consent ? (
            <div className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-4">
              <p className="body m-0 text-ink">Before uploading a photo of your ID, allow the check.</p>
              <p className="caption m-0 text-text-muted">
                The photo is used only to confirm you&apos;re a real person and isn&apos;t stored. Read the{" "}
                <Link href="/legal/id-check" className="text-brand-blue underline">
                  ID check notice
                </Link>
                .
              </p>
              <Button variant="secondary" size="compact" disabled={busy} onClick={() => void allow()}>
                Allow the ID check
              </Button>
            </div>
          ) : (
            <>
              <div className="flex flex-col gap-2">
                <label className="label text-ink" htmlFor="id-document">
                  Document
                </label>
                <select
                  id="id-document"
                  value={document}
                  onChange={(e) => setDocument(e.target.value)}
                  className="h-input rounded-md border border-border-control bg-surface-card px-3.5 text-base text-ink outline-none focus:outline-2 focus:outline-brand-blue"
                >
                  {ID_DOCUMENTS[expert.market].map((doc) => (
                    <option key={doc.value} value={doc.value}>
                      {doc.label}
                    </option>
                  ))}
                </select>
              </div>
              <input ref={inputRef} type="file" accept="image/jpeg,image/png,image/heic" hidden onChange={onFile} />
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                className="flex min-h-40 flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border-dashed bg-surface-subtle p-6 text-center"
              >
                <IdCardIcon size={32} className="text-brand-blue" />
                <span className="label text-brand-blue">{file ? file.name : "Choose a photo of your ID"}</span>
                <span className="caption m-0 text-text-muted">JPEG, PNG or HEIC, up to 10 MB</span>
              </button>
              <Button disabled={!file || busy} busy={busy} onClick={() => void submit()}>
                Send for verification
              </Button>
            </>
          )}
          {info && <Callout variant="info">{info}</Callout>}
          {error && <Callout variant="consent">{error}</Callout>}
        </>
      )}
    </section>
  );
}

function CredentialSection({ expert, todo }: { expert: ExpertOut; todo: ExpertiseOut[] }) {
  const [error, setError] = useState("");

  return (
    <section className="flex flex-col gap-3">
      <h2 className="h3 m-0 text-ink">2. Your registrations</h2>
      {expert.expertises.length === 0 && <p className="caption m-0 text-text-muted">No expertises yet.</p>}
      {expert.expertises
        .filter((item) => item.status !== "not_me")
        .map((item) =>
          item.credential === "missing" || item.credential === "rejected" ? (
            <CredentialForm key={item.expertise} item={item} onError={setError} />
          ) : (
            <SelectableCard
              key={item.expertise}
              leading={
                <IconTile>
                  <AwardIcon />
                </IconTile>
              }
              title={item.title}
              detail={credentialDetail(item)}
              state={item.credential === "verified" ? "connected" : "default"}
            />
          ),
        )}
      {todo.length === 0 && expert.expertises.length > 0 && (
        <p className="caption m-0 text-text-muted">No registrations left to send.</p>
      )}
      {error && <Callout variant="consent">{error}</Callout>}
    </section>
  );
}

function CredentialForm({ item, onError }: { item: ExpertiseOut; onError: (error: string) => void }) {
  const rule = item.credential_rule;
  const [register, setRegister] = useState(item.submitted?.register_name ?? rule?.registers[0] ?? "");
  const [otherRegister, setOtherRegister] = useState("");
  const [number, setNumber] = useState(item.submitted?.registration_number ?? "");
  const [nameOnRegister, setNameOnRegister] = useState(item.submitted?.name_on_register ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  if (!rule) {
    return (
      <SelectableCard
        leading={
          <IconTile>
            <AwardIcon />
          </IconTile>
        }
        title={item.title}
        detail="Wi's team will review how to check this one."
      />
    );
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const chosenRegister = register === "__other" ? otherRegister.trim() : register.trim();
    if (!chosenRegister || !number.trim()) {
      onError("Enter the register and your registration number.");
      return;
    }
    setBusy(true);
    onError("");
    try {
      let updated = await submitCredential(item.expertise, {
        register_name: chosenRegister,
        registration_number: number.trim(),
        name_on_register: nameOnRegister.trim() || null,
      });
      setExpert(updated);
      if (file && rule?.file_accepted) {
        updated = await uploadCertificate(item.expertise, file);
        setExpert(updated);
        setFile(null);
      }
    } catch (err) {
      onError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3 rounded-xl border border-border-subtle bg-surface-card p-4">
      <div className="flex flex-col gap-0.5">
        <span className="label text-ink">{item.title}</span>
        <span className="caption text-text-secondary">{rule.what}</span>
        {item.credential === "rejected" && item.credential_note && (
          <span className="caption text-danger-text">{item.credential_note}</span>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <label className="label text-ink" htmlFor={`register-${item.expertise}`}>
          Register
        </label>
        <select
          id={`register-${item.expertise}`}
          value={register}
          onChange={(e) => setRegister(e.target.value)}
          className="h-input rounded-md border border-border-control bg-surface-card px-3.5 text-base text-ink outline-none focus:outline-2 focus:outline-brand-blue"
        >
          {rule.registers.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
          <option value="__other">Somewhere else</option>
        </select>
      </div>
      {register === "__other" && (
        <TextField label="Register or body" value={otherRegister} onChange={(e) => setOtherRegister(e.target.value)} />
      )}
      <TextField
        label={rule.number_label}
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        helper="Public data in the register, not a personal ID."
      />
      <TextField label="Name on the register (optional)" value={nameOnRegister} onChange={(e) => setNameOnRegister(e.target.value)} />
      {rule.file_accepted && (
        <>
          <input ref={inputRef} type="file" accept="application/pdf,image/jpeg,image/png" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <Button type="button" variant="secondary" size="compact" onClick={() => inputRef.current?.click()}>
            {file ? file.name : "Attach the certificate (optional)"}
          </Button>
        </>
      )}
      <Button type="submit" disabled={busy} busy={busy}>
        Send for review
      </Button>
    </form>
  );
}

function credentialDetail(item: ExpertiseOut): string {
  const scope = item.covers.join(", ") || item.title;
  switch (item.credential) {
    case "pending":
      return "In review · Wi's team is checking your registration";
    case "verified":
      return `Registration verified · ${scope}`;
    case "not_required":
      return `No registration needed · ${scope}`;
    case "unclassified":
      return `New to Wi · our team will review it · ${scope}`;
    default:
      return scope;
  }
}

function failureText(failure: string | null): string {
  switch (failure) {
    case "unreadable":
      return "We couldn't read the photo.";
    case "not_genuine":
      return "That doesn't look like a genuine document.";
    case "name_mismatch":
      return "The name on the ID doesn't match your profile.";
    case "expired":
      return "That document looks expired.";
    default:
      return "We couldn't verify your identity.";
  }
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "already_verified") return "Your identity is already verified.";
    if (error.code === "check_in_progress") return "A check is already in progress.";
    if (error.code === "too_many_attempts") return "Too many attempts today. Try again tomorrow.";
    if (error.code === "consent_required") return "Allow the check first.";
    if (error.status === 413) return "That file is too large.";
    if (error.status === 415) return "That file type isn't supported.";
    if (error.code === "expertise_not_confirmed") return "Confirm that expertise on your profile first.";
    if (error.code === "credential_not_required") return "That expertise doesn't need a registration.";
    return error.message;
  }
  return "Something went wrong. Try again.";
}
