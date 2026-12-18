#!/bin/sh
# Thin wrapper: find Python 3.10+ and run install.py with the same arguments.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
for py in python3 python python3.15 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    exec "$py" "$here/install.py" "$@"
  fi
done
echo "install.sh: Python 3.10 or newer not found. Install it from https://www.python.org/downloads/" >&2
exit 2
