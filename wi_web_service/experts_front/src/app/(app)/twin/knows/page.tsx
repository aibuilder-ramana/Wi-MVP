"use client";
// "What it knows": the expert's teaching (rules and examples), their sources
// with the points Wi learned, their profile, the counter and Delete everything.
// The source review (tachar puntos) arrives with X07; here the points are read-only.
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Button,
  Callout,
  LinkIcon,
  LearnedItem,
  ScreenHeader,
  ScreenTitle,
  Sheet,
  SourceRow,
  Spinner,
  type SourceStatus,
} from "@/components/ui";
import { AddSourceSheet } from "@/components/app/twin/AddSourceSheet";
import { AppShell } from "@/components/app/AppShell";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/twin";
import { useExpert } from "@/lib/expert/store";

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function sourceDetail(count: number): string {
  return `${count} ${count === 1 ? "point" : "points"}`;
}

export default function WhatItKnows() {
  const router = useRouter();
  const calendar = useExpert().expert?.features.calendar ?? false;
  const [knowledge, setKnowledge] = useState<api.KnowledgeOut | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "off" | "error">("loading");
  const [error, setError] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [addSourceOpen, setAddSourceOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  async function load() {
    setStatus("loading");
    setError("");
    try {
      setKnowledge(await api.getKnowledge());
      setStatus("ready");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setStatus("off");
        return;
      }
      setStatus("error");
      setError(errorText(err));
    }
  }

  useEffect(() => {
    // Initial fetch: the state changes happen inside the async load, not in this render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, []);

  async function removeAll() {
    setDeleting(true);
    setError("");
    try {
      await api.deleteKnowledge();
      setConfirmOpen(false);
      await load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setDeleting(false);
    }
  }

  const profile = (knowledge?.profile.profile ?? {}) as Record<string, unknown>;
  const headline = text(profile.headline);
  const about = text(profile.about);
  const city = text(profile.city);
  const source = knowledge?.profile.source;
  const sources = (knowledge?.sources ?? []).filter(
    (item): item is Omit<api.KnowledgeSource, "status"> & { status: SourceStatus } => item.status !== "removed",
  );

  return (
    <AppShell
      title="What it knows"
      active="twin"
      expertOnly
      header={
        <ScreenHeader
          label="What it knows"
          logo={false}
          onBack={() => router.push("/twin")}
          backLabel="Back to Twin"
        />
      }
    >
      {status === "loading" && (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      )}

      {status === "off" && (
        <Callout variant="consent">Training your twin isn&apos;t available yet.</Callout>
      )}

      {status === "error" && (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{error}</Callout>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      )}

      {status === "ready" && knowledge && (
        <>
          <ScreenTitle
            title="What your twin knows"
            intro="Only you can see this. It is what your twin uses when it answers as you."
          />
          <p className="body m-0 text-text-secondary">
            Your twin has learned <strong className="text-ink">{knowledge.count}</strong>{" "}
            {knowledge.count === 1 ? "thing" : "things"} from you.
          </p>

          <section className="flex flex-col gap-3">
            <h2 className="h2 m-0 text-ink">Your teaching</h2>
            {knowledge.rules.length === 0 && knowledge.examples.length === 0 ? (
              <p className="caption m-0 text-text-muted">Nothing yet. Pick and confirm teaches it.</p>
            ) : (
              <div className="flex flex-col gap-2">
                {knowledge.rules.map((rule) => (
                  <div key={rule.id} className="flex flex-col gap-1 rounded-xl border border-border-subtle bg-surface-card p-3.5">
                    <p className="body m-0 text-ink">{rule.text}</p>
                    <span className="caption text-text-secondary">
                      {rule.origin === "manual" ? "Your rule" : "From a correction"}
                    </span>
                  </div>
                ))}
                {knowledge.examples.map((example) => (
                  <div key={example.id} className="flex flex-col gap-1 rounded-xl border border-border-subtle bg-surface-card p-3.5">
                    <p className="body m-0 text-ink">{example.question}</p>
                    <p className="caption m-0 text-text-secondary">Your answer: {example.answer}</p>
                    <span className="caption text-text-muted">
                      {example.kind === "corrected" ? "You corrected this" : "You approved this"}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="flex flex-col gap-3">
            <h2 className="h2 m-0 text-ink">Your sources</h2>
            {sources.length === 0 && (
              <p className="caption m-0 text-text-muted">No sources yet. Add one to teach your twin more.</p>
            )}
            <Button variant="secondary" icon={<LinkIcon />} onClick={() => setAddSourceOpen(true)} className="lg:w-auto lg:min-w-[168px] lg:self-start">
              Add a source
            </Button>
            {sources.length > 0 && (
              <div className="flex flex-col gap-2">
                {sources.map((item) => (
                  <div key={item.id} className="flex flex-col gap-2">
                    <SourceRow
                      href={`/twin/source?s=${item.id}`}
                      title={item.title ?? "Source"}
                      kind={item.kind}
                      role={item.role}
                      status={item.status}
                      detail={sourceDetail(item.learned.length)}
                    />
                    {item.learned.length > 0 && (
                      <div className="flex flex-col gap-0.5 pl-2">
                        {item.learned.map((point) => (
                          <LearnedItem key={point.id} text={point.text} state={point.status} />
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="flex flex-col gap-3">
            <h2 className="h2 m-0 text-ink">Your profile</h2>
            <div className="flex flex-col gap-1 rounded-xl border border-border-subtle bg-surface-card p-3.5">
              <p className="label m-0 text-ink">{headline || "Your expert profile"}</p>
              {about && <p className="body m-0 text-text-secondary">{about}</p>}
              {city && <p className="caption m-0 text-text-muted">{city}</p>}
              {source && (
                <p className="caption m-0 text-text-muted">
                  From your profile: {source.file_name ?? source.linkedin_url ?? source.kind ?? "your onboarding"}.
                </p>
              )}
            </div>
          </section>

          {!calendar && (
            <button
              type="button"
              onClick={() => setConfirmOpen(true)}
              className="action-text self-start text-danger-text"
            >
              Delete everything your twin knows
            </button>
          )}

          {addSourceOpen && (
            <AddSourceSheet
              onClose={() => setAddSourceOpen(false)}
              onAdded={(source) => {
                setAddSourceOpen(false);
                router.push(`/twin/source?s=${source.id}`);
              }}
            />
          )}
          {!calendar && (
            <Sheet open={confirmOpen} onClose={() => setConfirmOpen(false)} title="Delete everything your twin knows?">
              <div className="flex flex-col gap-4">
                <p className="body m-0 text-text-secondary">
                  This deletes every source, learned point, rule and example. Your profile stays. This can&apos;t be undone.
                </p>
                {error && <Callout variant="consent">{error}</Callout>}
                <Button variant="secondary" onClick={() => setConfirmOpen(false)} disabled={deleting}>
                  Cancel
                </Button>
                <Button onClick={() => void removeAll()} busy={deleting}>Delete everything</Button>
              </div>
            </Sheet>
          )}
        </>
      )}
    </AppShell>
  );
}
