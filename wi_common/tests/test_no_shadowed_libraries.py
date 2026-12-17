"""No service folder or module may share a name with an installed library.

Each Dockerfile copies its service straight into /app (COPY <service> /app)
and runs there, so /app is first on sys.path: a folder /app/<name> hides
the library <name> for every `import <name>` in the container. Live
2026-12-04: wi_web_service/mcp/ hid the MCP SDK, and wi-web-service failed
to start with "No module named 'mcp.server.auth'" - tests passed because
locally the folder sits under wi_web_service/. Hence wi_web_service/connectors/claude_mcp/.
"""
import importlib.metadata
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _services_copied_into_app() -> list[Path]:
    found = []
    for dockerfile in ROOT.glob("**/Dockerfile"):
        if "node_modules" in dockerfile.parts:
            continue
        for match in re.finditer(r"^COPY\s+(\S+)\s+/app\s*$", dockerfile.read_text(), re.MULTILINE):
            found.append(ROOT / match.group(1))
    return sorted(set(found))


def _top_level_names(service: Path) -> set[str]:
    names = set()
    for entry in service.iterdir():
        if entry.name.startswith(("_", ".")) or entry.name in {"tests", "static", "pages", "build"}:
            continue
        if entry.is_dir() and (entry / "__init__.py").exists():
            names.add(entry.name)
        elif entry.suffix == ".py":
            names.add(entry.stem)
    return names


TOP_LEVEL = importlib.metadata.packages_distributions()      # import name -> distributions providing it


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _locked(service: Path) -> set[str]:
    """The distributions the service's image installs (its requirements.lock)."""
    lock = service / "requirements.lock"
    if not lock.exists():
        return set()
    return {_norm(line.split("==")[0]) for line in lock.read_text().splitlines() if "==" in line}


def _libraries_in_image(service: Path) -> set[str]:
    locked = _locked(service)
    return {name for name, dists in TOP_LEVEL.items() if any(_norm(d) in locked for d in dists)}


def test_the_dockerfiles_are_found():
    assert ROOT / "wi_web_service" in _services_copied_into_app()


def test_it_would_have_caught_the_mcp_folder():
    assert "mcp" in _libraries_in_image(ROOT / "wi_web_service")


@pytest.mark.parametrize("service", _services_copied_into_app(), ids=lambda p: p.name)
def test_no_service_folder_hides_an_installed_library(service):
    clashes = sorted(_top_level_names(service) & _libraries_in_image(service))
    assert clashes == [], f"{service.name}: {clashes} would hide the installed library of the same name in /app"
