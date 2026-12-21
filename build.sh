#!/bin/sh
# Build HELLSHAFT: art -> data, then assemble build/hellshaft.prg and build/hellshaft.lbl.
# Exits non-zero on any error.
set -e
cd "$(dirname "$0")"
mkdir -p build
python3 tools/mkdata.py build
rm -f build/hellshaft.prg build/hellshaft.lbl
xa -I src -I build -l build/hellshaft.lbl -o build/hellshaft.prg src/main.s
[ -s build/hellshaft.prg ] || { echo "build: empty output" >&2; exit 1; }
echo "build: $(wc -c < build/hellshaft.prg | tr -d ' ') bytes -> build/hellshaft.prg"
