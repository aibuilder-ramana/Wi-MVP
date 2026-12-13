"use client";
// The export needs an index.html at /experts; this is the entry.
// Old flow: signed in with chats (an expert, or a user with a chat with an expert) -> /chats;
// anything else -> /onboarding.
// V2 (D42): no session -> the Google start; expert in onboarding -> their step; expert done ->
// Profile; a plain user with chats keeps /chats and one without them starts the onboarding.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Screen, Spinner } from "@/components/ui";
import { getChats } from "@/lib/api/chats";
import { useSession } from "@/lib/chats/session";
import { pathFor } from "@/lib/expert/routing";
import { useExpert } from "@/lib/expert/store";
import { useSigninConfig } from "@/lib/expert/use-signin-config";

export default function Home() {
  const router = useRouter();
  const session = useSession();
  const config = useSigninConfig();
  const expertState = useExpert();

  useEffect(() => {
    if (!config || session.status === "loading") return;
    if (session.status !== "ready") {
      router.replace(config.onboarding_v2 ? "/onboarding/start" : "/onboarding");
      return;
    }

    if (config.onboarding_v2) {
      if (expertState.status === "loading") return;
      if (expertState.expert) {
        router.replace(expertState.expert.lifecycle === "onboarding" ? pathFor(expertState.expert) : "/me");
        return;
      }
      if (session.isExpert) {
        router.replace("/me");
        return;
      }
      let cancelled = false;
      getChats()
        .then(({ chats }) => {
          if (!cancelled) router.replace(chats.some((chat) => chat.kind === "expert") ? "/chats" : "/onboarding/start");
        })
        .catch(() => {
          if (!cancelled) router.replace("/onboarding/start");
        });
      return () => {
        cancelled = true;
      };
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
  }, [config, session, expertState.status, expertState.expert, router]);

  return (
    <Screen>
      <div className="flex flex-1 items-center justify-center">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </Screen>
  );
}
