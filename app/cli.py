"""Commands behind run.py. Runs inside the virtual environment."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from .seed import ensure_database, remove_database

ROOT = Path(__file__).resolve().parent.parent
DEMO_DB = ROOT / "data" / "demo.db"
LARGE_DB = ROOT / "data" / "large.db"
LARGE_ROWS = 100_000


def prepare(large: bool) -> Path:
    path = LARGE_DB if large else DEMO_DB
    started = time.perf_counter()
    if ensure_database(path, LARGE_ROWS if large else 0):
        extra = f" with {LARGE_ROWS:,} extra East certificates" if large else ""
        print(f"Created {path}{extra} in {time.perf_counter() - started:.1f}s")
    else:
        print(f"Using existing {path}")
    return path


def serve(large: bool, host: str, port: int) -> None:
    import uvicorn

    os.environ["OCEAN_DB"] = str(prepare(large))
    print(f"\n  Certificate Admin Console: http://{host}:{port}\n", flush=True)
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")


def verify() -> int:
    """Run the scenarios. Each group has its own database and server, so the
    long A6 group can run beside the others."""
    groups = [
        ["A1TenantIsolation", "A2RetrySafety", "A3KeyMisuse"],
        ["A4LearnerOutcomes", "A5LocalDates", "A7RevocationAudit", "SearchAndCsvDetails"],
        ["A6ExportGrowth"],
    ]
    runs = [
        subprocess.Popen(
            [sys.executable, "-m", "unittest", "-v",
             *(f"tests.test_acceptance.{name}" for name in group)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        for group in groups
    ]
    for run in runs:
        print(run.communicate()[0])
    failed = any(run.returncode for run in runs)
    print("VERIFICATION FAILED" if failed else "All scenarios passed (A1-A7)")
    return int(failed)


def main() -> None:
    parser = argparse.ArgumentParser(prog="run.py", description="Certificate Admin Console")
    parser.add_argument(
        "command", nargs="?", default="start", choices=["start", "generate", "reset", "verify"],
        help="start (default): run the app. generate: create data/large.db with 100,000 extra "
        "East certificates. reset: recreate the database. verify: check scenarios A1-A7.",
    )
    parser.add_argument("--large", action="store_true", help="use data/large.db (start, reset)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "start":
        serve(args.large, args.host, args.port)
    elif args.command == "generate":
        prepare(large=True)
    elif args.command == "reset":
        try:
            remove_database(LARGE_DB if args.large else DEMO_DB)
        except PermissionError:  # Windows refuses to delete a file that is in use
            sys.exit("The database is in use. Stop the running app first, then reset.")
        prepare(args.large)
    elif args.command == "verify":
        sys.exit(verify())


if __name__ == "__main__":
    main()
