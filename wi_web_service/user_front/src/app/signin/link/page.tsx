"use client";
// Where the WhatsApp sign-in link lands (owner, 2026-12-31: "tap the link and you're in").
// /l/<token> sends the browser here with the token in the #fragment (never sent to a server);
// this page signs in with a POST (wi_web_service auth/link_signin.py), then opens the chat.
import Link from "next/link";
import { useEffect, useState } from "react";
import { Logo, Spinner } from "@/components/ui";

export default function SignInLink() {
  const [error, setError] = useState("");

  useEffect(() => {
    const token = window.location.hash.slice(1);
    window.history.replaceState(null, "", window.location.pathname);   // the token leaves the address bar
    void (async () => {
      if (!token) {
        setError("This link is incomplete. Ask for a new one.");
        return;
      }
      try {
        const response = await fetch("/auth/link/open", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
        });
        if (response.ok) {
          window.location.replace("/");      // a full load: the new session cookie
          return;
        }
        setError(response.status === 429 ? "Too many tries. Please wait a few minutes."
          : "This link has expired or was already used. Ask for a new one.");
      } catch {
        setError("No connection. Please try again.");
      }
    })();
  }, []);

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-5 px-6 text-center">
      <Logo size={40} />
      {error ? (
        <>
          <p role="alert" className="m-0 max-w-[320px] text-[15px] leading-[22px] text-ink">{error}</p>
          <Link href="/?signup" className="text-[14px] font-medium text-ink underline underline-offset-2">Sign in again</Link>
        </>
      ) : (
        <p className="m-0 flex items-center gap-2 text-[15px] text-text-secondary"><Spinner size={16} />Signing you in…</p>
      )}
    </main>
  );
}
