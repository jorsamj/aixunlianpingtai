#!/usr/bin/env python3
"""CLI wrapper for the read-only authority cutover preflight."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.authority_cutover import main

if __name__ == "__main__":
    raise SystemExit(main())
