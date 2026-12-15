#!/bin/bash -e
# Host-side unit tests for the LCD HAT menu.  No Raspberry Pi or GPIO needed.
cd "$(dirname "$0")/.."
exec python3 -m unittest discover -s tests/lcdhat -p 'test_*.py' -v "$@"
