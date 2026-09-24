#!/usr/bin/env python3
"""Horse Racing Stats Explorer. Run: python3 explorer.py"""

import sys

if sys.version_info < (3, 8):
    sys.exit("Python 3.8 or newer is needed.")

from hrse.cli import main

if __name__ == "__main__":
    sys.exit(main())
