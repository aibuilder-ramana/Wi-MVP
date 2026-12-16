"""An expert's public profiles for the sign-up's "Here's what we found"
screen (owner, 2026-12-16; wi-expert asks, /internal/experts/find-links).

One Exa search for the expert's name and city: the expert asked for it on
that screen ("We only look at public pages"), so their own name and city -
nothing else about them - are the query. At most MAX_LINKS results, one per
site, each with the site's name and the page's title. The expert keeps,
edits or removes them before anything is used.
"""
import logging
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.answers.write import exa
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.experts.find_links")

MAX_LINKS = 6
_SITES = {
    "linkedin.com": "LinkedIn", "medium.com": "Medium", "github.com": "GitHub", "x.com": "X",
    "twitter.com": "X", "youtube.com": "YouTube", "instagram.com": "Instagram", "facebook.com": "Facebook",
    "substack.com": "Substack", "scholar.google.com": "Google Scholar", "researchgate.net": "ResearchGate",
    "practo.com": "Practo", "justdial.com": "Justdial",
}


@dataclass(frozen=True)
class Link:
    url: str
    label: str     # the site: "LinkedIn", "Medium", or the host
    title: str     # the page's title, short


def site_of(url: str) -> tuple[str, str]:
    """(the host without www., its label)."""
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    for domain, label in _SITES.items():
        if host == domain or host.endswith("." + domain):
            return domain, label
    return host, host


def pick(results: list[exa.ExaResult]) -> list[Link]:
    """One link per site, in Exa's order, MAX_LINKS at most."""
    seen: set[str] = set()
    links: list[Link] = []
    for result in results:
        site, label = site_of(result.url)
        if not site or site in seen:
            continue
        seen.add(site)
        links.append(Link(url=result.url, label=label, title=(result.title or "")[:120]))
        if len(links) == MAX_LINKS:
            break
    return links


async def find(name: str, city: str, country: str | None, user_id: uuid.UUID | None = None) -> list[Link]:
    """[] when there is no name, no key, the budget is spent or Exa fails."""
    query = " ".join(p for p in (name.strip(), city.strip()) if p)
    if not name.strip():
        return []
    try:
        results = await exa.search(f"{query} profile", api_key=get_settings().agent.exa_api_key, num_results=10,
                                   usage=LLMUsage(Feature.EXPERT_ONBOARDING, user_id), country=country)
    except exa.ExaUnavailable:
        logger.warning("expert link search unavailable")
        return []
    links = pick(results)
    logger.info("expert link search", extra={"found": len(links)})
    return links
