from __future__ import annotations

import ast
from pathlib import Path


def _provider_business_logic_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        else:
            continue
        for module in modules:
            parts = module.split(".")
            if "api" in parts or "domain" in parts:
                violations.append(module)
    return violations


def test_receive_channels_with_ast_scan_detects_no_provider_imports() -> None:
    receive_root = (
        Path(__file__).resolve().parents[2] / "src" / "iopp_django" / "receive_channels"
    )
    offenders: list[str] = []
    for path in receive_root.rglob("*.py"):
        forbidden = _provider_business_logic_imports(path)
        if forbidden:
            rel_path = path.relative_to(receive_root)
            offenders.append(f"{rel_path}: {', '.join(sorted(set(forbidden)))}")
    assert offenders == []