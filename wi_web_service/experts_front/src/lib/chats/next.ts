// The login's `next` parameter: where to go after the code is verified.
// It comes from the URL, so it is untrusted: only internal paths of this app are
// accepted (no other origin, no `//host`, no scheme, no backslashes), never the
// login itself (it would loop). Anything else falls back to the chat list.

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const FALLBACK = "/chats";

/** An app route for `router.replace` (without the base path): `next` if it is safe, else `/chats`. */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || raw.length > 512) return FALLBACK;
  // Control characters and backslashes are how `/\evil.com` style tricks start.
  if (/[\u0000-\u001f\u007f\\]/.test(raw)) return FALLBACK;
  // Only paths of this app: `/experts/...`.
  const prefix = `${BASE_PATH}/`;
  if (!raw.startsWith(prefix) || raw.startsWith("//")) return FALLBACK;
  let url: URL;
  try {
    url = new URL(raw, "http://app.invalid");
  } catch {
    return FALLBACK;
  }
  // `..` segments are resolved by the URL parser: the result must still be inside the app.
  if (url.origin !== "http://app.invalid" || !url.pathname.startsWith(prefix)) return FALLBACK;
  const route = url.pathname.slice(BASE_PATH.length);
  // `/experts//evil.com` would leave `//evil.com` once the base path is stripped.
  if (route.startsWith("//")) return FALLBACK;
  if (route === "/login" || route.startsWith("/login/")) return FALLBACK;
  return `${route}${url.search}${url.hash}`;
}

/** The login URL that brings the person back to where they were (app route + query, e.g. `/chat?c=...`). */
export function loginPathFor(currentFullPath: string): string {
  return `/login?next=${encodeURIComponent(currentFullPath)}`;
}
