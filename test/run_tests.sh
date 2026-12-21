#!/bin/sh
# Closed-loop test suite for HELLSHAFT: builds nothing, runs build/hellshaft.prg in headless xvic.
# Watchdog: the whole run, and every emulator it starts, is under timeout -k 5.
# Usage: test/run_tests.sh [test numbers...]
cd "$(dirname "$0")/.." || exit 2
exec timeout -k 5 600 python3 test/run_tests.py "$@"
