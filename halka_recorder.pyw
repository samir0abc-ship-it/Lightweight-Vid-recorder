"""Double-click this file to open Halka Recorder."""

import sys

if sys.platform != "win32":
    raise SystemExit("Halka Recorder sirf Windows par chalta hai.")

from recorder.app import main

if __name__ == "__main__":
    main()
