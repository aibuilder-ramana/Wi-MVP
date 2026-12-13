"use client";
// "Your rules": rules in the expert's own words, which the twin follows in
// every chat. Add, edit and delete; rules proposed after a correction land here.
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Button, Callout, ScreenHeader, ScreenTitle, Spinner, TextAction, TextArea } from "@/components/ui";
import { AppShell } from "@/components/app/AppShell";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/twin";

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

export default function RulesPage() {
  return (
    <Suspense fallback={<RulesLoading />}>
      <RulesView />
    </Suspense>
  );
}

function RulesLoading() {
  return (
    <AppShell title="Your rules" active="twin" expertOnly>
      <div className="flex flex-1 items-center justify-center py-10">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </AppShell>
  );
}

function RulesView() {
  const router = useRouter();
  const [rules, setRules] = useState<api.KnowledgeRule[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "off" | "error">("loading");
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const knowledge = await api.getKnowledge();
      setRules(knowledge.rules);
      setStatus("ready");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setStatus("off");
        return;
      }
      setStatus("error");
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    // Initial fetch; the state changes happen inside the async load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const add = async () => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.createRule(draft.trim());
      setDraft("");
      setAdding(false);
      await load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!editingId || !editDraft.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api.patchRule(editingId, editDraft.trim());
      setRules((current) => current.map((rule) => (rule.id === updated.id ? updated : rule)));
      setEditingId(null);
      setEditDraft("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteRule(id);
      setRules((current) => current.filter((rule) => rule.id !== id));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AppShell
      title="Your rules"
      active="twin"
      expertOnly
      header={
        <ScreenHeader label="Your rules" logo={false} onBack={() => router.push("/twin")} backLabel="Back to Twin" />
      }
    >
      {status === "loading" && (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      )}
      {status === "off" && <Callout variant="consent">Rules aren&apos;t available yet.</Callout>}
      {status === "error" && (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{error}</Callout>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      )}
      {status === "ready" && (
        <>
          <ScreenTitle
            title="Your rules"
            intro="Rules in your words. Your twin follows them in every chat."
          />
          {error && <Callout variant="consent">{error}</Callout>}
          {adding ? (
            <div className="flex flex-col gap-3">
              <TextArea
                label="Your rule"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                rows={3}
                maxLength={300}
                placeholder="For example: I never recommend specific stocks."
              />
              <Button onClick={() => void add()} busy={busy} disabled={!draft.trim()}>Save rule</Button>
              <TextAction onClick={() => { setAdding(false); setDraft(""); }} disabled={busy}>Cancel</TextAction>
            </div>
          ) : (
            <Button variant="secondary" onClick={() => setAdding(true)}>Add a rule</Button>
          )}

          {rules.length === 0 ? (
            <p className="caption m-0 text-text-muted">No rules yet. Add one to guide your twin.</p>
          ) : (
            <div className="flex flex-col gap-2">
              {rules.map((rule) => (
                <div key={rule.id} className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-3.5">
                  {editingId === rule.id ? (
                    <>
                      <TextArea
                        label="Your rule"
                        value={editDraft}
                        onChange={(event) => setEditDraft(event.target.value)}
                        rows={3}
                        maxLength={300}
                      />
                      <div className="flex items-center justify-between gap-3">
                        <Button size="compact" onClick={() => void save()} busy={busy} disabled={!editDraft.trim()}>
                          Save
                        </Button>
                        <TextAction onClick={() => { setEditingId(null); setEditDraft(""); }} disabled={busy}>
                          Cancel
                        </TextAction>
                      </div>
                    </>
                  ) : (
                    <>
                      <p className="body m-0 text-ink">{rule.text}</p>
                      <div className="flex items-center justify-between gap-3">
                        <span className="caption text-text-secondary">
                          {rule.origin === "manual" ? "Your rule" : "From a correction"}
                        </span>
                        <div className="flex gap-4">
                          <TextAction onClick={() => { setEditingId(rule.id); setEditDraft(rule.text); }} disabled={busy}>
                            Edit
                          </TextAction>
                          <TextAction onClick={() => void remove(rule.id)} disabled={busy}>Delete</TextAction>
                        </div>
                      </div>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </AppShell>
  );
}
