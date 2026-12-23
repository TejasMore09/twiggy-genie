"""Business rules must not depend on how they are reached. See DESIGN.md section 2.1."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
FORBIDDEN = {
    "domain": ("sqlalchemy", "fastapi", "mcp", "langgraph", "app.db", "app.services", "app.api"),
    "services": ("fastapi", "mcp", "langgraph", "app.api", "app.mcp_server", "app.agent"),
    "api": ("sqlalchemy", "app.db.models"),
    "mcp_server": ("sqlalchemy", "app.db.models", "app.api"),
    "agent": ("sqlalchemy", "fastapi", "app.db.models", "app.api"),
}
# It reports on the database itself.
ALLOWED = {APP / "api" / "health.py"}


def imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return found


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_layer_imports(layer: str) -> None:
    files = [path for path in (APP / layer).rglob("*.py") if path not in ALLOWED]
    assert files
    for path in files:
        for name in imports(path):
            for banned in FORBIDDEN[layer]:
                assert name != banned and not name.startswith(f"{banned}."), f"{path.name}: {name}"
