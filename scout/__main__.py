"""``python -m scout`` does the same as ``scout``."""

import sys

from scout.cli import main

if __name__ == "__main__":
    sys.exit(main())
