import Link from "next/link";
import type { ReactNode } from "react";
import { Callout, Screen, ScreenHeader, ScreenTitle } from "@/components/ui";

/** Shared shell for the four short placeholder legal texts (v1). */
export function LegalPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Screen header={<ScreenHeader label="Wi Experts · Legal" />}>
      <ScreenTitle title={title} />
      <Callout variant="consent">
        Draft — placeholder text, to be replaced by the reviewed version.
      </Callout>
      <div className="body m-0 flex flex-col gap-3 text-text-secondary">{children}</div>
      <Link href="/onboarding/start" className="link-text min-h-touch text-brand-blue">
        Back to Wi Experts
      </Link>
    </Screen>
  );
}
