"use client";
// The owner's demo-expert inbox (wi_web_service/expert_gate/demo_inbox.py): who
// can be opened and who is open now. A plain fetch, never apiFetch: anyone else
// gets a 404 (or a 401 signed out) and simply sees nothing, never a redirect.
import { useEffect, useState } from "react";

export type DemoInbox = { experts: { id: string; name: string }[]; acting: string | null };

let cached: Promise<DemoInbox | null> | null = null;

export function loadDemoInbox(fresh = false): Promise<DemoInbox | null> {
  if (!cached || fresh) {
    cached = fetch("/api/demo-inbox", { credentials: "same-origin", cache: "no-store" })
      .then((r) => (r.ok ? (r.json() as Promise<DemoInbox>) : null))
      .catch(() => null);
  }
  return cached;
}

export async function actAs(expertId: string | null): Promise<DemoInbox | null> {
  const r = await fetch("/api/demo-inbox/act-as", {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expert_id: expertId }),
  });
  cached = null;
  return r.ok ? ((await r.json()) as DemoInbox) : null;
}

/** null until known, and for everyone who isn't an owner. */
export function useDemoInbox(): DemoInbox | null {
  const [inbox, setInbox] = useState<DemoInbox | null>(null);
  useEffect(() => {
    let live = true;
    void loadDemoInbox().then((value) => live && setInbox(value));
    return () => {
      live = false;
    };
  }, []);
  return inbox;
}
