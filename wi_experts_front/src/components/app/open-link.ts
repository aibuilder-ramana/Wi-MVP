// Where an in-app link from a message goes (see classifyHref in components/ui/markdown.ts).
//   /experts/...  a page of this app: the router navigates (it adds the base path itself).
//   /c/...        a short link: the server sets the session and redirects, so a full navigation in the same tab.
import type { useRouter } from "next/navigation";

const APP_BASE = "/experts";

export function openInternalLink(router: ReturnType<typeof useRouter>, path: string) {
  if (path.startsWith(`${APP_BASE}/`)) router.push(path.slice(APP_BASE.length));
  else window.location.assign(path);
}
