"use client";

import { useEffect, useState } from "react";

export type Receipt = {
  used: string;
  left: string;
  low: boolean;
  preview?: boolean;
  breakdown: { key: "ai" | "web_research"; credits: string }[];
};

export function CreditLine({ receipt }: { receipt?: Receipt }) {
  if (!receipt) return null;
  return (
    <details className="mt-1 text-xs leading-5 text-text-secondary">
      <summary className="cursor-pointer list-none hover:underline">
        ◈ {receipt.used} credits {receipt.preview ? "estimated" : "used"} · {receipt.left} left
        {receipt.low && " · Running low"}
      </summary>
      {receipt.breakdown.map(({ key, credits }) => (
        <div key={key}>{key === "ai" ? "AI processing" : "Web research"} · {credits}</div>
      ))}
    </details>
  );
}

export function CreditBalance() {
  const [balance, setBalance] = useState<string>();
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    let version = 0;
    async function load(welcome = false) {
      const request = ++version;
      try {
        const res = await fetch("/api/usage?summary=true" + (welcome ? "&welcome=true" : ""), { cache: "no-store" });
        if (!res.ok) throw new Error();
        const data = await res.json();
        if (active && data.welcome) setNotice(data.welcome);
        if (active && request === version) setBalance(data.enabled ? data.balance : undefined);
      } catch {
        if (active && request === version) setBalance(undefined);
      }
    }
    function update(event: Event) {
      if (event instanceof CustomEvent && event.detail) setNotice(event.detail);
      void load();
    }
    const timer = window.setTimeout(() => load(true), 0);
    window.addEventListener("focus", update);
    window.addEventListener("wi:credits", update);
    return () => {
      active = false;
      window.clearTimeout(timer);
      window.removeEventListener("focus", update);
      window.removeEventListener("wi:credits", update);
    };
  }, []);

  return (
    <>
      {balance && (
        <a href="/settings/usage" aria-label={balance + " Wi Credits left. View usage"}
           className="shrink-0 whitespace-nowrap rounded-full bg-surface-subtle px-2 py-1.5 text-xs font-medium tabular-nums text-ink no-underline hover:underline">
          ◈ {balance}<span className="hidden sm:inline"> credits</span>
        </a>
      )}
      {notice && (
        <div role="status" className="fixed inset-x-3 top-16 z-50 mx-auto flex max-w-md items-start gap-3 rounded-xl border border-border-subtle bg-surface-card p-4 text-sm font-normal text-ink shadow-lg">
          <div className="flex-1">{notice} <a href="/settings/usage" className="underline">View usage</a></div>
          <button type="button" aria-label="Dismiss" onClick={() => setNotice("")}>✕</button>
        </div>
      )}
    </>
  );
}
