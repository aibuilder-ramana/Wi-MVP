"""Every package folder is listed in pyproject.toml, so the Docker image's
install includes it. A folder missing from the list could fail to import in
production while working in a checkout."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_package_is_listed_in_pyproject():
    on_disk = {
        "wi_super_root" + ("." + ".".join(d.relative_to(ROOT).parts) if d != ROOT else "")
        for d in [ROOT, *ROOT.rglob("*")]
        if d.is_dir() and (d / "__init__.py").exists() and not {"__pycache__", "tests"} & set(d.parts)
    }
    listed = set(re.findall(r'^\s+"(wi_super_root[\w.]*)",$', (ROOT / "pyproject.toml").read_text(), re.M))
    assert on_disk == listed


def test_the_container_starts_the_server_module():
    assert '"wi_super_root.server:app"' in (ROOT / "Dockerfile").read_text()
