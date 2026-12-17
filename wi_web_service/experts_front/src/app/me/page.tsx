"use client";
// Profile. An expert sees their home after onboarding: one ladder
// (profile ready, verified by Wi (bookable), payouts arranged by hand in v1; the server's
// lifecycle and identity_check decide what's next). A plain user sees a placeholder and is
// never sent to the onboarding from here. With chats off (404) this is the expert area as
// it was before chats: no footer and its own onboarding guard.
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { AppShell } from "@/components/app/AppShell";
import { AppTabBar } from "@/components/app/AppTabBar";
import { ExpertDashboard } from "@/components/app/ExpertDashboard";
import {
  AwardIcon,
  Badge,
  Button,
  Callout,
  CalendarIcon,
  IconTile,
  InfoCard,
  LockIcon,
  NavRow,
  Screen,
  ScreenHeader,
  SelectableCard,
  MessageCircleIcon,
  SettingsIcon,
  SetupSteps,
  Sheet,
  ShieldIcon,
  Spinner,
  UserIcon,
  type MenuItem,
  type SetupStep,
} from "@/components/ui";
import type { ExpertOut, ExpertiseOut } from "@/lib/api/types";
import { useSession } from "@/lib/chats/session";
import { refresh } from "@/lib/expert/store";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";
import { formatDuration, formatMoney } from "@/lib/onboarding/pricing";

export default function Profile() {
  const session = useSession(); // AppShell handles the signed-out redirect
  if (session.status === "unavailable") return <ExpertArea chats={false} />;
  if (session.status === "ready" && session.isExpert) return <ExpertArea chats />;
  return (
    <AppShell title="Profile" active="me" wide>
      <InfoCard icon={<UserIcon />}>Your profile will live here.</InfoCard>
    </AppShell>
  );
}

/** The expert's area. `chats`: the app footer is on and the header says "Profile". */
function ExpertArea({ chats }: { chats: boolean }) {
  const state = useExpertAreaGuard();
  const router = useRouter();
  const expert = state.expert;
  const label = chats ? "Profile" : "Expert area";
  const nav = chats ? <AppTabBar active="me" /> : undefined;
  const [legalOpen, setLegalOpen] = useState(false);
  const session = useSession();

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={<ScreenHeader label={label} logo={!chats} />} nav={nav}>
        <div className="flex flex-1 items-center justify-center">
          {state.status === "error" ? (
            <div className="flex flex-col items-center gap-3">
              <Callout variant="consent">{state.error ?? "Something went wrong."}</Callout>
              <Button onClick={() => void refresh()}>Try again</Button>
            </div>
          ) : (
            <Spinner size={24} className="text-brand-blue" />
          )}
        </div>
      </Screen>
    );
  }

  // With the calendar flag, Settings leaves the tab bar and lives here (D29).
  // User view (owner, 2026-12-16): back to the chat with Wi - the user app, outside /experts.
  const userView: MenuItem = {
    id: "user-view", label: "User view", icon: <MessageCircleIcon />,
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- the user app, outside /experts
    onSelect: () => window.location.assign("/"),
  };
  const menuItems: MenuItem[] = expert.features.calendar
    ? [
        userView,
        { id: "settings", label: "Settings", icon: <SettingsIcon />, onSelect: () => router.push("/settings") },
        { id: "legal", label: "Terms and privacy", icon: <ShieldIcon />, onSelect: () => setLegalOpen(true) },
      ]
    : [userView];

  const v2 = Boolean(expert.features.onboarding_v2);
  const name = fullName(expert) || "Your Expert area";
  // V2 finishes verified: the badge comes from the lifecycle, not an ID check.
  const verified = v2
    ? expert.bookable || expert.lifecycle === "silver" || expert.lifecycle === "gold"
    : expert.identity_check.status === "verified";
  const pending = expert.identity_check.status === "pending";
  const credential = expert.expertises.find((item) => item.status !== "not_me" && item.credential === "verified");
  const todo = expert.expertises.filter(
    (item) => item.status !== "not_me" && (item.credential === "missing" || item.credential === "rejected"),
  );

  const legal = legalOpen && (
    <Sheet open onClose={() => setLegalOpen(false)} title="Terms and privacy">
      <nav className="flex flex-col gap-3" aria-label="Terms and privacy">
        <NavRow href="/legal/terms" icon={<ShieldIcon />} title="Terms" detail="The rules for using Wi" />
        <NavRow href="/legal/privacy" icon={<LockIcon />} title="Privacy" detail="What we collect and why" />
      </nav>
    </Sheet>
  );

  if (v2) {
    // The dashboard (owner, 2026-12-17): the canvas's, one column on a phone, two on a wide screen.
    return (
      <Screen header={<ScreenHeader label={label} logo={!chats} menuItems={menuItems} />} nav={nav} wide>
        <ExpertDashboard expert={expert} verified={verified} onLegal={() => setLegalOpen(true)}
                         twin={session.status === "ready" ? session.me.twin : null} />
        {legal}
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label={label} logo={!chats} menuItems={menuItems} />}
      nav={nav}
      footer={footerFor(expert, verified, todo.length > 0, v2)}
    >
      <div className="flex flex-col items-start gap-2">
        <h1 className="h1 m-0 text-ink">{name}</h1>
        {expert.profile && <p className="body m-0 text-text-secondary">{expert.profile.headline}</p>}
        {verified && (
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="verified">Verified by Wi</Badge>
            {credential && <Badge variant="credential">{credentialBadge(credential)}</Badge>}
          </div>
        )}
        {expert.blocked && (
          <Callout variant="consent">
            Your expert account is blocked. Contact support if you think this is a mistake.
          </Callout>
        )}
      </div>

      {!v2 && (
        <section className="flex flex-col gap-3">
          <h2 className="h3 m-0 text-ink">Your setup</h2>
          <SetupSteps label="Your setup" steps={ladder(expert, verified, pending)} />
        </section>
      )}

      <section className="flex flex-col gap-3">
        <h2 className="h3 m-0 text-ink">Your work</h2>
        <p className="caption m-0 text-text-secondary">
          {v2 ? "How Wi describes what you do." : "How Wi describes what you do. Some kinds of work need a registration Wi checks."}
        </p>
        {expert.expertises.length === 0 && (
          <p className="caption m-0 text-text-muted">No expertises yet. Finish your profile first.</p>
        )}
        {expert.expertises
          .filter((item) => item.status !== "not_me")
          .map((item) =>
            !v2 && (item.credential === "missing" || item.credential === "rejected") ? (
              <NavRow
                key={item.expertise}
                href="/me/verify"
                icon={<AwardIcon />}
                title={item.title}
                detail={expertiseDetail(item)}
              />
            ) : (
              <SelectableCard
                key={item.expertise}
                leading={
                  <IconTile>
                    <AwardIcon />
                  </IconTile>
                }
                title={item.title}
                detail={expertiseDetail(item)}
                state={item.credential === "verified" ? "connected" : "default"}
              />
            ),
          )}
      </section>

      <nav className="flex flex-col gap-3" aria-label="Your Wi">
        {(!expert.features.calendar || v2) && (
          <NavRow
            href="/onboarding/consultations"
            icon={<CalendarIcon />}
            title="Your consultations"
            detail={
              expert.offerings
                .map((o) => `${formatDuration(o.duration_minutes)} · ${formatMoney(o.price_minor / 100, o.currency)}`)
                .join("  ·  ") || "Not set"
            }
          />
        )}
        <NavRow
          href="/onboarding/profile"
          icon={<UserIcon />}
          title="Your profile"
          detail={expert.profile?.headline ?? ""}
        />
      </nav>

      {legalOpen && (
        <Sheet open onClose={() => setLegalOpen(false)} title="Terms and privacy">
          <nav className="flex flex-col gap-3" aria-label="Terms and privacy">
            <NavRow
              href="/legal/terms"
              icon={<ShieldIcon />}
              title="Terms"
              detail="The rules for using Wi"
            />
            <NavRow
              href="/legal/privacy"
              icon={<LockIcon />}
              title="Privacy"
              detail="What we collect and why"
            />
          </nav>
        </Sheet>
      )}
    </Screen>
  );
}

function fullName(expert: ExpertOut): string {
  if (!expert.identity) return "";
  return [expert.identity.first_name, expert.identity.last_name].filter(Boolean).join(" ");
}

function ladder(expert: ExpertOut, verified: boolean, pending: boolean): SetupStep[] {
  const payouts = expert.lifecycle === "silver" || expert.lifecycle === "gold";
  return [
    {
      title: "Your profile",
      detail: `Ready · ${expert.offerings.length} consultation${expert.offerings.length === 1 ? "" : "s"}`,
      status: "done",
    },
    {
      title: "Get verified",
      status: verified ? "done" : pending ? "review" : "next",
      detail: verified
        ? "Verified by Wi · people can book you"
        : pending
          ? "We're checking your ID"
          : "About 2 min · so people can book you",
      href: verified || pending ? undefined : "/me/verify",
    },
    {
      title: "Get paid",
      status: payouts ? "review" : "later",
      detail: verified
        ? "We'll contact you about payouts"
        : "Opens once you're verified",
    },
  ];
}

/** The sticky footer, or undefined when there is nothing to ask for (a bare
 * <Footer/> element would still render the empty bar around nothing). */
function footerFor(expert: ExpertOut, verified: boolean, todo: boolean, v2: boolean): ReactNode {
  if (expert.blocked || v2) return undefined;
  if (!verified) {
    return <Button href="/me/verify">Get verified</Button>;
  }
  if (todo) {
    return <Button href="/me/verify">Add your registration</Button>;
  }
  return undefined;
}

function expertiseDetail(item: ExpertiseOut): string {
  const scope = item.covers.join(", ") || item.title;
  switch (item.credential) {
    case "missing":
      return "Add your registration · Wi checks it at the source";
    case "pending":
      return "In review · Wi's team is checking your registration";
    case "verified":
      return `Registration verified · ${scope}`;
    case "rejected":
      return "We couldn't confirm it · send it again";
    case "unclassified":
      return `New to Wi · our team will review it · ${scope}`;
    default:
      return scope;
  }
}

function credentialBadge(item: ExpertiseOut): string {
  const register = item.submitted?.register_name ?? "";
  return register ? `${item.title} · ${register}` : item.title;
}
