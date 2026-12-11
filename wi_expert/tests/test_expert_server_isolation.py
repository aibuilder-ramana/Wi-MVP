"""wi-expert never depends on wi-web-service (plan-expert-server, S03).

They are two services: wi-expert gets no SESSION_SECRET_KEY, no web settings
and no web code. Everything they share lives in wi_common. Two checks: no file
under wi_expert/ imports wi_web_service (by reading the imports), and loading
the whole app does not pull the package in (by running it in a fresh
interpreter, so nothing another test imported can hide it).
"""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = "wi_web_service"


def _imported_modules(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
    return modules


def test_no_file_of_wi_expert_imports_the_web_service():
    offenders = sorted(
        f"{path.relative_to(ROOT)}: {name}"
        for path in ROOT.rglob("*.py")
        for name in _imported_modules(path)
        if name == FORBIDDEN or name.startswith(FORBIDDEN + ".")
    )
    assert offenders == []


def test_loading_the_app_does_not_load_the_web_service():
    code = (
        "import sys; import wi_expert.main; "
        f"loaded = sorted(m for m in sys.modules if m == '{FORBIDDEN}' or m.startswith('{FORBIDDEN}.')); "
        "print(loaded); sys.exit(1 if loaded else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT.parent, timeout=120)  # noqa: S603
    assert result.returncode == 0, result.stdout + result.stderr


def _reads_the_session_secret(path: Path) -> bool:
    """Code, not comments: the setting `.session.secret_key` or the variable name as a string."""
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Attribute) and node.attr == "secret_key" and isinstance(node.value, ast.Attribute) \
                and node.value.attr == "session":
            return True
        if isinstance(node, ast.Constant) and node.value == "SESSION_SECRET_KEY":
            return True
    return False


def test_the_moved_code_does_not_read_the_session_secret():
    """The one change to the moved code besides imports: it signs with
    EXPERT_SIGNING_KEY. SESSION_SECRET_KEY would let wi-expert forge sessions."""
    offenders = sorted(str(p.relative_to(ROOT)) for p in ROOT.rglob("*.py") if p.parent.name != "tests" and _reads_the_session_secret(p))
    assert offenders == []
