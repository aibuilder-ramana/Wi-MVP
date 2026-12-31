"use client";
// One source (`/twin/source?s={id}`): Wi's reading state, the points it learned
// for the expert to keep or cross out, and the active source afterwards.
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Button, Callout, LearnedItem, ScreenHeader, ScreenTitle, SourceRow, Spinner, TextAction } from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/twin";

const ERRORS: Record<string, string> = {
  unsafe_url: "That link isn't allowed. Use a public website or page.",
  timeout: "That page took too long to answer. Try another link.",
  too_large: "That page is too large to read.",
  robots: "That site asks not to be read automatically.",
  task_limit: "This one needed more work than I can do in a single message, so I stopped before finishing. You haven't been charged. Try asking it in smaller parts, one question at a time.",
  daily_budget: "Wi is very busy right now and has paused new answers for a little while. Please try again later. You haven't been charged.",
  no_text: "We couldn't find readable text in that source.",
  interrupted: "Reading was interrupted. Try again.",
  unsupported: "That type of page isn't supported.",
  reupload: "Upload the file again from Add a source.",
};

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

function sourceError(code: string | null | undefined): string {
  return (code && ERRORS[code]) || "We couldn't read that source. Try another link or upload a file.";
}

function SourceLoading() {
  return (
    <AppShell title="Source" active="twin" expertOnly>
      <div className="flex flex-1 items-center justify-center py-10">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </AppShell>
  );
}

export default function SourcePage() {
  return (
    <Suspense fallback={<SourceLoading />}>
      <SourceRoute />
    </Suspense>
  );
}

function SourceRoute() {
  const router = useRouter();
  const id = useSearchParams().get("s") ?? "";
  if (!id) {
    return (
      <AppShell title="Source" active="twin" expertOnly header={<ScreenHeader label="Source" logo={false} onBack={() => router.push("/twin/knows")} backLabel="Back to What it knows" />}>
        <Callout variant="consent">We couldn&apos;t find that source.</Callout>
      </AppShell>
    );
  }
  return <SourceView id={id} />;
}

function SourceView({ id }: { id: string }) {
  const router = useRouter();
  const [source, setSource] = useState<api.KnowledgeSource | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "off" | "error">("loading");
  const [error, setError] = useState("");
  const [points, setPoints] = useState<Record<string, "kept" | "dropped">>({});
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const found = await api.getSource(id);
      setSource(found);
      setStatus("ready");
      setPoints(Object.fromEntries(found.learned.map((point) => [
        point.id, point.status === "dropped" ? "dropped" as const : "kept" as const,
      ])));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setStatus("off");
        return;
      }
      setStatus("error");
      setError(errorText(err));
    }
  }, [id]);

  useEffect(() => {
    // Initial fetch; the state changes happen inside the async load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  useEffect(() => {
    const handler = (event: Event) => {
      const detail = (event as CustomEvent<{ source_id?: string }>).detail;
      if (detail?.source_id === id) void load();
    };
    window.addEventListener("wi:twin-source", handler);
    return () => window.removeEventListener("wi:twin-source", handler);
  }, [id, load]);

  useEffect(() => {
    if (source?.status !== "reading") return;
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [source?.status, load]);

  const toggle = (pointId: string) => {
    setPoints((current) => ({
      ...current,
      [pointId]: current[pointId] === "dropped" ? "kept" : "dropped",
    }));
  };

  const confirm = async () => {
    if (!source) return;
    setSaving(true);
    setError("");
    try {
      const kept = source.learned.filter((point) => points[point.id] !== "dropped").map((point) => point.id);
      const dropped = source.learned.filter((point) => points[point.id] === "dropped").map((point) => point.id);
      setSource(await api.reviewSource(source.id, kept, dropped));
      router.push("/twin/knows");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const retry = async () => {
    if (!source) return;
    setSaving(true);
    setError("");
    try {
      setSource(await api.retrySource(source.id));
      setStatus("ready");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const rowStatus = source?.status === "removed" ? "failed" : source?.status;

  return (
    <AppShell
      title="Source"
      active="twin"
      expertOnly
      header={
        <ScreenHeader
          label="Source"
          logo={false}
          onBack={() => router.push("/twin/knows")}
          backLabel="Back to What it knows"
        />
      }
    >
      {status === "loading" && (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      )}
      {status === "off" && <Callout variant="consent">We couldn&apos;t find that source.</Callout>}
      {status === "error" && (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{error}</Callout>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      )}
      {status === "ready" && source && (
        <>
          <ScreenTitle title={source.title ?? "Source"} intro="What Wi learned from this source is yours to keep or cross out." />
          <SourceRow
            title={source.title ?? "Source"}
            kind={source.kind}
            role={source.role}
            status={rowStatus ?? "failed"}
            detail={`${source.learned.length} ${source.learned.length === 1 ? "point" : "points"}`}
          />

          {source.status === "reading" && (
            <div className="flex flex-col gap-2">
              <p className="caption m-0 flex items-center gap-2 text-text-secondary">
                <Spinner size={16} className="text-brand-blue" /> Wi is reading this source. This can take a minute.
              </p>
            </div>
          )}

          {source.status === "failed" && (
            <div className="flex flex-col gap-3">
              <Callout variant="consent">{sourceError(source.error)}</Callout>
              {source.kind === "file" ? (
                <Button variant="secondary" onClick={() => router.push("/twin")}>Add the file again</Button>
              ) : (
                <Button variant="secondary" onClick={() => void retry()} busy={saving}>Try again</Button>
              )}
            </div>
          )}

          {source.status === "review" && (
            <div className="flex flex-col gap-3">
              <h2 className="h2 m-0 text-ink">What Wi learned</h2>
              <p className="caption m-0 text-text-secondary">
                Cross out anything that isn&apos;t right. Nothing enters your twin until you confirm.
              </p>
              {source.learned.length === 0 ? (
                <Callout variant="consent">We couldn&apos;t find points to keep from this source.</Callout>
              ) : (
                <div className="flex flex-col gap-0.5">
                  {source.learned.map((point) => (
                    <LearnedItem
                      key={point.id}
                      text={point.text}
                      state={points[point.id] ?? "kept"}
                      onToggle={() => toggle(point.id)}
                    />
                  ))}
                </div>
              )}
              {error && <Callout variant="consent">{error}</Callout>}
              <Button onClick={() => void confirm()} busy={saving}>Keep these and teach my twin</Button>
            </div>
          )}

          {source.status === "active" && (
            <div className="flex flex-col gap-3">
              <Callout variant="info">This source is active. Your twin uses it in the chats.</Callout>
              <h2 className="h2 m-0 text-ink">What Wi knows from it</h2>
              <div className="flex flex-col gap-0.5">
                {source.learned.map((point) => (
                  <LearnedItem key={point.id} text={point.text} state={point.status} />
                ))}
              </div>
            </div>
          )}

          {source.status !== "reading" && source.status !== "failed" && source.status !== "review" && (
            <TextAction onClick={() => router.push("/twin/knows")}>Back to What it knows</TextAction>
          )}
        </>
      )}
    </AppShell>
  );
}
