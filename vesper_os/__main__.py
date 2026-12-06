"""Command-line entry point: ``python -m vesper_os``.

Examples
--------
    # Run the voice-first loop (falls back to console input without a mic):
    python -m vesper_os

    # One-shot text command, dry-run (no side effects, no keys needed):
    python -m vesper_os --text "find the latest AI news and summarise it" --dry-run

    # Print the plan only, as JSON:
    python -m vesper_os --text "remind me tomorrow to call mom" --plan-only

    # List every registered tool / connector health:
    python -m vesper_os --list-tools
    python -m vesper_os --health

    # Vesper Forge — the self-learning coding loop:
    python -m vesper_os forge practice "Build a small FastAPI health endpoint and test it"
    python -m vesper_os forge lessons "FastAPI error"
    python -m vesper_os forge export
    python -m vesper_os forge stats
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path


def _force_utf8_stdout() -> None:
    """Windows consoles default to cp1252 and choke on ✓/•/— in output."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def _add_forge_subcommand(subparsers) -> None:
    forge_p = subparsers.add_parser("forge", help="Vesper Forge: the self-learning coding loop")
    forge_sub = forge_p.add_subparsers(dest="forge_cmd", required=True)

    practice_p = forge_sub.add_parser("practice", help="attempt a small coding task in a sandbox and learn from it")
    practice_p.add_argument("task", help="short description of the task to practice")

    lessons_p = forge_sub.add_parser("lessons", help="retrieve relevant past lessons")
    lessons_p.add_argument("query", help="keywords / error message to search for")
    lessons_p.add_argument("--tags", help="comma-separated tags to filter by", default="")
    lessons_p.add_argument("--limit", type=int, default=5)

    forge_sub.add_parser("export", help="export all learning records to JSONL")

    forge_sub.add_parser("stats", help="print learning store statistics")

    serve_p = forge_sub.add_parser("serve", help="run the optional Forge REST API (requires fastapi + uvicorn)")
    serve_p.add_argument("--port", type=int, default=8791)


def _run_forge(args) -> int:
    from .forge import Forge

    forge = Forge(str(Path(__file__).parent / "runtime"))
    if args.forge_cmd == "practice":
        print(forge.practice(args.task))
    elif args.forge_cmd == "lessons":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()] or None
        print(forge.lessons(args.query, tags=tags, limit=args.limit))
    elif args.forge_cmd == "export":
        print(forge.export())
    elif args.forge_cmd == "stats":
        stats = forge.stats()
        print(f"Total records: {stats['total_records']}")
        print(f"By status: {stats['by_status']}")
        print(f"Average confidence: {stats['average_confidence']}")
    elif args.forge_cmd == "serve":
        try:
            import uvicorn
        except ImportError:
            print("Forge API requires 'fastapi' and 'uvicorn': pip install fastapi uvicorn")
            return 1
        uvicorn.run("vesper_os.forge.api:app", port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdout()
    parser = argparse.ArgumentParser(prog="vesper_os", description="VESPER OS")
    parser.add_argument("--text", "-t", help="run a single command and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="do not perform side-effecting tool calls")
    parser.add_argument("--plan-only", action="store_true",
                        help="print the generated plan as JSON, do not execute")
    parser.add_argument("--list-tools", action="store_true",
                        help="list all registered tools and exit")
    parser.add_argument("--health", action="store_true",
                        help="print per-connector health and exit")
    parser.add_argument("--no-monolith", action="store_true",
                        help="do not import vesper.py; use lightweight fallbacks")
    parser.add_argument("--mount-external", action="store_true",
                        help="also mount external MCP servers from external/servers.json")
    parser.add_argument("-v", "--verbose", action="store_true")

    subparsers = parser.add_subparsers(dest="command")
    _add_forge_subcommand(subparsers)

    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.command == "forge":
        return _run_forge(args)

    from .app import VesperOS

    os_ = VesperOS(
        prefer_monolith=not args.no_monolith,
        mount_external=args.mount_external or None,
    )

    if args.list_tools:
        for name in os_.list_tools():
            spec = os_.registry.get(name)
            print(f"{name:38s} {spec.description}")
        print(f"\n{len(os_.registry)} tools.")
        return 0

    if args.health:
        diag = os_.diagnostics()
        print("\nVESPER OS — system diagnostics\n" + "=" * 40)
        print("Subsystems:")
        for name, (ok, msg) in diag["subsystems"].items():
            print(f"  {'[ok]' if ok else '[--]'} {name:12s} {msg}")
        c = diag["counts"]
        print(f"\nCounts: {c['tools']} tools · {c['loaded_connectors']}/"
              f"{c['connectors']} connectors loaded\n")
        print("Connectors:")
        for conn, (ok, msg) in sorted(diag["connectors"].items()):
            print(f"  {'[ok]' if ok else '[--]'} {conn:18s} {msg}")
        return 0

    if args.plan_only:
        if not args.text:
            parser.error("--plan-only requires --text")
        plan = os_.plan_only(args.text)
        print(plan.to_json())
        return 0

    if args.text:
        reply = os_.handle(args.text, dry_run=args.dry_run)
        print("\n" + reply + "\n")
        return 0

    # No text → interactive voice/console loop.
    os_.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
