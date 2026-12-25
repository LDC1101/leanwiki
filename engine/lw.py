#!/usr/bin/env python3
"""LeanWiki's command line. In a wiki: python3 .leanwiki/lw.py <command>; python3 .leanwiki/lw.py --help."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True          # no __pycache__ beside the engine in the repo
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import yaml  # noqa: F401
except ImportError:                     # no PyYAML installed: the copy that ships with the engine
    sys.path.append(str(Path(__file__).resolve().parent / 'leanwiki' / '_vendor'))

from leanwiki.cli import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
