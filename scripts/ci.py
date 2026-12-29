from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

_PKG_ROOT = Path(__file__).resolve().parent.parent


def _run_checked(args: Sequence[str], *, cwd: Path | None = None) -> None:
    completed = subprocess.run(list(args), cwd=cwd, check=False)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def _resolve_workspace() -> Path:
    github_workspace = os.environ.get("GITHUB_WORKSPACE")
    if github_workspace:
        return Path(github_workspace)
    monorepo_root = _PKG_ROOT.parent.parent
    if (monorepo_root / "pyproject.toml").is_file() and (
        monorepo_root / "packages" / "iopp_django"
    ).is_dir():
        return monorepo_root
    return _PKG_ROOT


def main() -> None:
    workspace = _resolve_workspace()
    package_directory = os.environ.get("PACKAGE_DIRECTORY", "")
    uv_iopp = os.environ.get("UV_IOPP_PACKAGE", "iopp_http")
    if not package_directory:
        package_directory = (
            "packages/iopp_django"
            if (workspace / "packages" / "iopp_django").is_dir()
            else "."
        )

    pkg_root = workspace / package_directory
    os.chdir(workspace)

    local_iopp = workspace / "packages" / "iopp_http"
    if local_iopp.is_dir():
        os.environ["UV_PROJECT_ENVIRONMENT"] = str(workspace / ".venv")
        _run_checked(
            [
                "uv",
                "sync",
                "--locked",
                "--package",
                uv_iopp,
                "--extra",
                "dev",
            ]
        )
        _run_checked(
            [
                "uv",
                "sync",
                "--locked",
                "--directory",
                str(pkg_root.relative_to(workspace)),
                "--extra",
                "dev",
                "--extra",
                "tracing",
            ],
            cwd=workspace,
        )
        _run_checked(
            [
                "uv",
                "pip",
                "install",
                "-e",
                f"{local_iopp}[dev]",
            ],
            cwd=workspace,
        )
        _run_checked(["uv", "run", "pytest", "-q"], cwd=pkg_root)
    else:
        _run_checked(["uv", "sync", "--locked", "--extra", "dev", "--extra", "tracing"])
        os.chdir(pkg_root)
        _run_checked(["uv", "run", "pytest", "-q"])


if __name__ == "__main__":
    main()
    sys.exit(0)