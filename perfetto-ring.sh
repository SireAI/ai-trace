#!/usr/bin/env bash
# Compatibility entry point; prefer Python directly.
exec python3 "$(dirname -- "$0")/perfetto_ring.py" "$@"
