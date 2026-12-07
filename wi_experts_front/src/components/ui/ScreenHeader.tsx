// design-system/components/ScreenHeader/README.md
// Logo + header label + 6px progress bar. No "02 / 10" counters.
// The label is NOT the page title: don't repeat it in the h1.
//
// Deliberately NOT included: the mockup's fake browser bar ("Wi Experts" +
// beta.getwi.app/... + × to return to WhatsApp). That simulated the in-app
// browser chrome; the real browser provides it.
import { Logo } from "./Logo";

export function ScreenHeader({
  label = "Building Your Wi",
  progress,
  logo = true,
}: {
  label?: string;
  /** The Wi mark next to the label. Off on the chats area's tab screens (Twin, Profile, Settings): title only. */
  logo?: boolean;
  /** 0–1. Omit to hide the bar. */
  progress?: number;
}) {
  const pct = progress === undefined ? null : Math.round(Math.min(1, Math.max(0, progress)) * 100);
  return (
    <header className="flex flex-col gap-3.5 border-b border-border-subtle bg-surface-card px-5 pt-4 pb-4">
      <div className="flex min-h-touch items-center gap-2.5">
        {logo && <Logo size={28} />}
        <span className="header-title flex-1 text-ink">{label}</span>
      </div>
      {pct !== null && (
        <div
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-1.5 overflow-hidden rounded-pill bg-border-subtle"
        >
          <div
            className="h-1.5 rounded-pill bg-brand-blue transition-[width] duration-500"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </header>
  );
}
