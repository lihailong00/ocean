#!/usr/bin/env python3
"""One command to install, seed and start the app:  python run.py

Uses only the standard library. It creates .venv, installs requirements.txt when
that file has changed, then hands over to app/cli.py. See: python run.py --help
"""
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = ROOT / "requirements.txt"
STAMP = VENV / "requirements.sha256"


def install():
    wanted = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    if PYTHON.exists() and STAMP.exists() and STAMP.read_text() == wanted:
        return
    print("Installing dependencies into .venv (first run only)...", flush=True)
    venv.create(VENV, with_pip=True, clear=True)
    subprocess.check_call(
        [str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check",
         "-r", str(REQUIREMENTS)]
    )
    STAMP.write_text(wanted)


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11 or newer is required. This is %s." % sys.version.split()[0])
    install()
    try:
        sys.exit(subprocess.call([str(PYTHON), "-m", "app.cli", *sys.argv[1:]], cwd=ROOT))
    except KeyboardInterrupt:
        pass
