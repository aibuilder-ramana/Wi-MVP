// design-system/components/ProfileHeader/README.md
// The top of the expert's public profile: a big avatar, the name (the screen's one h1), the headline and one
// line of facts ("Mumbai · 8 years of experience"). A verified expert gets one "Verified by Wi" badge under the name.
import { Avatar } from "./Avatar";
import { Badge } from "./Badge";

export function ProfileHeader({
  name,
  avatarSrc,
  headline,
  facts,
  verified = false,
}: {
  name: string;
  avatarSrc?: string;
  headline?: string;
  /** Short facts, joined with " · ". */
  facts?: string[];
  /** Wi verified the real person: one "Verified by Wi" badge under the name. */
  verified?: boolean;
}) {
  return (
    <div className="flex items-center gap-4">
      <Avatar name={name} src={avatarSrc} size="lg" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h1 className="h2 m-0 text-ink">{name}</h1>
        {verified && (
          <div>
            <Badge variant="verified">Verified by Wi</Badge>
          </div>
        )}
        {headline && <p className="body m-0 text-text-secondary">{headline}</p>}
        {facts && facts.length > 0 && <p className="caption m-0 text-text-muted">{facts.join(" · ")}</p>}
      </div>
    </div>
  );
}

/** A titled block of the profile ("About", "Expertise", "Consultations"). */
export function ProfileSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="h3 m-0 text-ink">{title}</h2>
      {children}
    </section>
  );
}
