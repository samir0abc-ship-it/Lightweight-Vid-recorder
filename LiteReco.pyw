"""Double-click this file to open LiteReco."""

import sys

if sys.platform != "win32":
    raise SystemExit("LiteReco sirf Windows par chalta hai.")

from recorder.app import main

if __name__ == "__main__":
    main()
