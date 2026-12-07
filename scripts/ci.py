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
    uv_iopp = os.environ.get("UV_IOPP_PACKAGE", "iopp")
    uv_django = os.environ.get("UV_DJANGO_PACKAGE", "iopp-django")
    if not package_directory:
        package_directory = (
            "packages/iopp_django"
            if (workspace / "packages" / "iopp_django").is_dir()
            else "."
        )

    pkg_root = workspace / package_directory
    os.chdir(workspace)

    if (workspace / "packages" / "iopp").is_dir():
        _run_checked(
            [
                "uv",
                "sync",
                "--locked",
                "--package",
                uv_iopp,
                "--extra",
                "dev",
                "--package",
                uv_django,
                "--extra",
                "dev",
                "--extra",
                "tracing",
            ]
        )
    else:
        _run_checked(["uv", "sync", "--locked", "--extra", "dev", "--extra", "tracing"])

    os.chdir(pkg_root)
    if (workspace / "packages" / "iopp").is_dir():
        _run_checked(["uv", "run", "--package", uv_django, "pytest", "-q"])
    else:
        _run_checked(["uv", "run", "pytest", "-q"])


if __name__ == "__main__":
    main()
    sys.exit(0)