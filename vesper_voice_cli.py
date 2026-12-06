"""PyInstaller-safe entry point for the lightweight VESPER OS runner."""

from vesper_os.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main())
