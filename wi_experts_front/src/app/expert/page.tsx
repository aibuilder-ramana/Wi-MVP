"use client";
// An expert's public profile as the user sees it (`/expert?c={id}`, 00-producto.md §5.5). Back to the chat. No
// footer, like the chat screens. Data: GET /api/chats/{id}/expert (through the store); nothing private comes in it.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { AppShell } from "@/components/app/AppShell";
import {
  Badge,
  Button,
  Callout,
  ConsultationRow,
  ProfileHeader,
  ProfileSection,
  ScreenHeader,
  Spinner,
} from "@/components/ui";
import { loadExpertProfile, useExpertProfile } from "@/lib/chats/store";
import type { ExpertProfile as Profile } from "@/lib/chats/types";

export default function ExpertProfilePage() {
  return (
    <Suspense fallback={<ProfileScreen state={<Loading />} onBack={() => {}} />}>
      <ProfileRoute />
    </Suspense>
  );
}

function ProfileScreen({ state, onBack }: { state: React.ReactNode; onBack: () => void }) {
  return (
    <AppShell title="Expert profile" header={<ScreenHeader label="Expert profile" logo={false} onBack={onBack} backLabel="Back to chat" />}>
      {state}
    </AppShell>
  );
}

function Loading() {
  return (
    <div className="flex flex-1 items-center justify-center">
      <Spinner size={24} className="text-brand-blue" />
    </div>
  );
}

function ProfileRoute() {
  const router = useRouter();
  const chatId = useSearchParams().get("c") ?? "";
  const entry = useExpertProfile(chatId || null);

  useEffect(() => {
    if (chatId) void loadExpertProfile(chatId);
  }, [chatId]);

  const toChat = () => router.push(chatId ? `/chat?c=${encodeURIComponent(chatId)}` : "/chats");

  let state: React.ReactNode;
  if (!chatId || entry?.status === "not_found") {
    state = (
      <div className="flex flex-1 flex-col items-center justify-center gap-4">
        <Callout variant="consent">This profile isn&apos;t available.</Callout>
        <Button onClick={() => router.push("/chats")}>Back to chats</Button>
      </div>
    );
  } else if (entry?.profile) {
    state = <ProfileBody profile={entry.profile} />;
  } else if (entry?.status === "error") {
    state = (
      <div className="flex flex-1 flex-col items-center justify-center gap-4">
        <Callout variant="consent">We couldn&apos;t load this profile.</Callout>
        <Button onClick={() => void loadExpertProfile(chatId)}>Try again</Button>
      </div>
    );
  } else {
    state = <Loading />;
  }
  return <ProfileScreen state={state} onBack={toChat} />;
}

function ProfileBody({ profile }: { profile: Profile }) {
  const facts = [
    profile.city,
    profile.years_experience !== null ? `${profile.years_experience} ${profile.years_experience === 1 ? "year" : "years"} of experience` : null,
  ].filter((f): f is string => Boolean(f));

  return (
    <>
      <ProfileHeader name={profile.name} avatarSrc={profile.avatar.url ?? undefined} headline={profile.headline ?? undefined} facts={facts} />
      {profile.about && (
        <ProfileSection title="About">
          <p className="body m-0 whitespace-pre-wrap text-text-secondary">{profile.about}</p>
        </ProfileSection>
      )}
      {profile.expertises.length > 0 && (
        <ProfileSection title="Expertise">
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {profile.expertises.map((e) => (
              <li key={e.id} className="flex min-h-touch items-center justify-between gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 py-2">
                <span className="label text-ink">{e.name}</span>
                {e.verified && <Badge variant="verified">Verified by Wi</Badge>}
              </li>
            ))}
          </ul>
        </ProfileSection>
      )}
      <ProfileSection title="Consultations">
        {profile.offerings.length === 0 ? (
          <p className="body m-0 text-text-secondary">No consultations yet.</p>
        ) : (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {profile.offerings.map((o) => (
              <li key={o.duration_minutes}>
                <ConsultationRow duration={`${o.duration_minutes} min`} price={o.price} />
              </li>
            ))}
          </ul>
        )}
      </ProfileSection>
    </>
  );
}
