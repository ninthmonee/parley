"""Make the tests import the package from ``apps/api/src``."""

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
API = TESTS.parent
SRC = API / 'src'

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
