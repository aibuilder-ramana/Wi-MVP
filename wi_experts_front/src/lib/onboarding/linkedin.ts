// Public LinkedIn profile URLs: linkedin.com/in/<slug>, with or without
// https://, www. or a country subdomain (in.linkedin.com), a trailing slash
// or query string. Company pages, posts and search links are not profiles.

const PROFILE = /^(?:https?:\/\/)?(?:[a-z]{2,3}\.)?linkedin\.com\/in\/([a-z0-9\-_%.]{3,100})\/?(?:[?#].*)?$/i;

/** The profile's canonical URL, or null when it isn't a profile link. */
export function linkedinProfileUrl(input: string): string | null {
  const m = PROFILE.exec(input.trim());
  return m ? `https://www.linkedin.com/in/${m[1].replace(/\/$/, "")}` : null;
}

/** "https://www.linkedin.com/in/arjun-mehra" → "linkedin.com/in/arjun-mehra". */
export const shortLinkedinUrl = (url: string) => url.replace(/^https?:\/\/(www\.)?/, "");
