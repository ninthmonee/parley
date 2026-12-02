#!/usr/bin/env python3
"""Start Parley from the repository without installing the package."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))

from parley.__main__ import main  # noqa: E402


if __name__ == '__main__':
    raise SystemExit(main())
