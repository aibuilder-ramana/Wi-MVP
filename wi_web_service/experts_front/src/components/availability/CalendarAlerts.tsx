"use client";
// A change in Google Calendar that touches a booked call: the expert decides.
// Checked on load, when the tab comes back and every half minute while open.
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui";
import { getAlerts, resolveAlert, type CalendarAlert } from "@/lib/availability/api";
import { whenLabel } from "@/lib/availability/format";

type Action = "keep" | "cancel" | "restore";

const COPY: Record<CalendarAlert["kind"], { title: string; actions: [Action, string][] }> = {
  conflict: { title: "Something else is now on top of a booked call", actions: [["keep", "Keep the call"], ["cancel", "Cancel the call"]] },
  event_moved: { title: "You moved a booked call in Google Calendar. The booking is still at its old time", actions: [["restore", "Put the event back"], ["keep", "Leave it"], ["cancel", "Cancel the call"]] },
  event_deleted: { title: "You deleted a booked call from Google Calendar. The booking is still on", actions: [["restore", "Add it again"], ["keep", "Leave it off"], ["cancel", "Cancel the call"]] },
};

export function CalendarAlerts() {
  const [alerts, setAlerts] = useState<CalendarAlert[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    // A 404 means this expert doesn't have alerts: show nothing.
    getAlerts().then((r) => setAlerts(r.alerts)).catch(() => {});
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, 30_000);
    window.addEventListener("focus", load);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", load); };
  }, [load]);

  async function resolve(alert: CalendarAlert, action: Action) {
    if (action === "cancel" && confirming !== alert.id) { setConfirming(alert.id); return; }
    setBusy(true);
    setError("");
    try {
      await resolveAlert(alert.id, action);
      setConfirming(null);
      load();
    } catch {
      setError("That didn't work. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  if (!alerts.length) return null;
  return (
    <div className="flex flex-col gap-2" aria-live="polite">
      {alerts.map((alert) => (
        <section key={alert.id} className="flex flex-col gap-2 rounded-2xl bg-warning-tint p-4 text-warning-ink">
          <strong className="text-[14.5px]">{COPY[alert.kind].title}</strong>
          <span className="text-[14px]">{alert.client_name} · {whenLabel(alert.starts_at, alert.timezone)}</span>
          <div className="flex flex-wrap gap-2 [&>*]:w-auto">
            {COPY[alert.kind].actions.map(([action, label]) => (
              <Button key={action} size="compact" variant={action === "cancel" && confirming === alert.id ? "danger" : "secondary"}
                      disabled={busy} onClick={() => void resolve(alert, action)}>
                {action === "cancel" && confirming === alert.id ? "Yes, cancel and tell them" : label}
              </Button>
            ))}
          </div>
        </section>
      ))}
      {error && <p role="alert" className="caption m-0 text-warning-ink">{error}</p>}
    </div>
  );
}
