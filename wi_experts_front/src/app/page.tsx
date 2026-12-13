"use client";
// The export needs an index.html at /experts; this is the entry.
//   - signed in with chats (an expert, or a user with a chat with an expert) -> /chats
//   - anything else (no session, chats off, an error, a user with no chats)  -> /onboarding, as before chats
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Screen, Spinner } from "@/components/ui";
import { getChats } from "@/lib/api/chats";
import { useSession } from "@/lib/chats/session";
import { useSigninConfig } from "@/lib/expert/use-signin-config";

export default function Home() {
  const router = useRouter();
  const session = useSession();
  const config = useSigninConfig();

  useEffect(() => {
    if (!config || session.status === "loading") return;
    if (session.status !== "ready") {
      // V2: no session goes straight to the Google start; the old flow keeps
      // its onboarding entry (phone etc.). The rest of / is V04's.
      router.replace(config.onboarding_v2 ? "/onboarding/start" : "/onboarding");
      return;
    }
    if (session.isExpert) {
      router.replace("/chats");
      return;
    }
    // A plain user: the chat list only if they have a chat with an expert (the list always
    // carries the Wi row); otherwise they came to become an expert, so the onboarding.
    let cancelled = false;
    getChats()
      .then(({ chats }) => {
        if (!cancelled) router.replace(chats.some((chat) => chat.kind === "expert") ? "/chats" : "/onboarding");
      })
      .catch(() => {
        if (!cancelled) router.replace("/onboarding");
      });
    return () => {
      cancelled = true;
    };
  }, [config, session, router]);

  return (
    <Screen>
      <div className="flex flex-1 items-center justify-center">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </Screen>
  );
}
