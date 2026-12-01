#!/bin/sh
# DiskWise launcher (Linux, running from source)
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
    exec python3 -m diskwise "$@"
fi
echo "python3 not found. Install Python 3 (e.g. sudo apt install python3 python3-tk)."
exit 1
