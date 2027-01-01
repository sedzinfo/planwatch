"""Starts the app: `python -m planwatch`, or this file by its path, as after a login."""

import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from planwatch.app import main  # noqa: E402

main()
