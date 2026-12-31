#!/usr/bin/env python3
"""Run the ARIS Math driver directly from an ARIS checkout or .aris/tools."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.math_loop.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
