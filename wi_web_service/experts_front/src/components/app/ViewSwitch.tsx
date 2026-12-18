"use client";
// User | Expert (owner, 2026-12-16): someone who is both switches views in one
// tap. User is the chat with Wi (the user app at the site root, outside /experts),
// so it is a full page load; Expert is this app.
export function ViewSwitch() {
  return (
    // In the screen header, top right (owner, 2026-12-18: not at the bottom of the menu, not its own bar).
    <div role="group" aria-label="Switch view" className="inline-flex shrink-0 rounded-pill bg-surface-subtle p-0.5 text-[13px] font-medium">
      <a href="/" className="rounded-pill px-3.5 py-1.5 text-text-secondary no-underline hover:text-ink">User</a>
      <span aria-current="page" className="rounded-pill bg-brand-blue px-3.5 py-1.5 text-white shadow-sm">Expert</span>
    </div>
  );
}
