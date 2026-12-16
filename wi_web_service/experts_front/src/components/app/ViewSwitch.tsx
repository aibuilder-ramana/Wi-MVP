"use client";
// User | Expert (owner, 2026-12-16): someone who is both switches views in one
// tap. User is the chat with Wi (the user app at the site root, outside /experts),
// so it is a full page load; Expert is this app.
export function ViewSwitch() {
  return (
    // A phone only: on a wide screen the sidebar has the switch.
    <div className="flex justify-end border-b border-border-subtle bg-surface-card px-5 py-2 lg:hidden">
      <div role="group" aria-label="Switch view" className="inline-flex rounded-pill bg-surface-subtle p-0.5 text-[13px] font-medium">
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- the user app at the site root, outside /experts */}
        <a href="/" className="rounded-pill px-3.5 py-1.5 text-text-secondary no-underline hover:text-ink">User</a>
        <span aria-current="page" className="rounded-pill bg-surface-card px-3.5 py-1.5 text-ink shadow-sm">Expert</span>
      </div>
    </div>
  );
}
