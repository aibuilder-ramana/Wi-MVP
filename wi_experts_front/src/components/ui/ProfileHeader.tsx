// design-system/components/ProfileHeader/README.md
// The top of the expert's public profile: a big avatar, the name (the screen's one h1), the headline and one
// line of facts ("Mumbai · 8 years of experience").
import { Avatar } from "./Avatar";

export function ProfileHeader({
  name,
  avatarSrc,
  headline,
  facts,
}: {
  name: string;
  avatarSrc?: string;
  headline?: string;
  /** Short facts, joined with " · ". */
  facts?: string[];
}) {
  return (
    <div className="flex items-center gap-4">
      <Avatar name={name} src={avatarSrc} size="lg" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h1 className="h2 m-0 text-ink">{name}</h1>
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
