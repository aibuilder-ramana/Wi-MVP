"""An expert's public profiles for the sign-up (experts/find_links.py): one
Exa search for their name and city, one link per site, six at most, each
named by its site. No name, no search; Exa down, nothing found."""
import pytest

from wi_super_root.agent.answers.write import exa
from wi_super_root.experts import find_links


def _r(url, title="t"):
    return exa.ExaResult(url=url, title=title, published=None, passages="p")


def test_one_link_per_site_named_by_its_site_six_at_most():
    results = [_r("https://www.linkedin.com/in/priya"), _r("https://in.linkedin.com/in/priya-2"),
               _r("https://medium.com/@priya"), _r("https://priya.vet/about"), *[_r(f"https://site{i}.test") for i in range(6)]]
    links = find_links.pick(results)
    assert [link.label for link in links][:3] == ["LinkedIn", "Medium", "priya.vet"]
    assert len(links) == find_links.MAX_LINKS and len({link.url for link in links}) == len(links)


async def test_no_name_means_no_search(monkeypatch):
    async def never(*args, **kwargs):
        raise AssertionError("searched")

    monkeypatch.setattr(find_links.exa, "search", never)
    assert await find_links.find("  ", "Pune", "IN") == []


@pytest.mark.parametrize("failure", [exa.ExaUnavailable("down")])
async def test_exa_down_finds_nothing(monkeypatch, failure):
    async def down(*args, **kwargs):
        raise failure

    monkeypatch.setattr(find_links.exa, "search", down)
    assert await find_links.find("Priya Sharma", "Pune", "IN") == []


async def test_the_query_is_the_name_and_city_only(monkeypatch):
    asked = []

    async def search(query, **kwargs):
        asked.append((query, kwargs["country"]))
        return [_r("https://www.linkedin.com/in/priya")]

    monkeypatch.setattr(find_links.exa, "search", search)
    links = await find_links.find("Priya Sharma", "Pune", "IN")
    assert asked == [("Priya Sharma Pune profile", "IN")] and links[0].label == "LinkedIn"
