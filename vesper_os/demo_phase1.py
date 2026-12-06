"""Demo script for Phase 1 Builder OS modules."""

from __future__ import annotations

from pathlib import Path

from .phase1 import BuilderOSPhase1


def main() -> None:
    root = Path.cwd()
    phase1 = BuilderOSPhase1(root, root / "runtime" / "builder_os")
    print(phase1.architecture_summary())
    print()
    print(phase1.handle("scan this project") or "No skill matched.")
    print()
    print(phase1.handle("diagnose dev environment") or "No skill matched.")


if __name__ == "__main__":
    main()
