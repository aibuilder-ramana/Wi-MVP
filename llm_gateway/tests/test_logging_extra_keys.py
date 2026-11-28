"""No logging call anywhere in the repo passes a reserved LogRecord name in
extra= ("thread", "name", "message", "created"...). Python raises KeyError
for those - inside an error handler that hides the original error and, on
2026-11-28, stopped the whole chat retention sweep."""
import ast
import logging
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESERVED = set(vars(logging.LogRecord("n", 0, "p", 0, "m", None, None))) | {"message", "asctime"}


def test_no_logging_extra_uses_a_reserved_name():
    hits = []
    for path in ROOT.rglob("*.py"):
        if {".venv", "node_modules", "__pycache__", ".git"} & set(path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg == "extra" and isinstance(keyword.value, ast.Dict):
                    hits += [f"{path.relative_to(ROOT)}:{node.lineno} {key.value!r}"
                             for key in keyword.value.keys
                             if isinstance(key, ast.Constant) and key.value in RESERVED]
    assert hits == []
