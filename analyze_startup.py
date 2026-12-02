#!/usr/bin/env python3
"""Compatibility entry point for the packaged startup skill."""
import runpy
from pathlib import Path

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parent /
                       'skills/android-startup/scripts/analyze_startup.py'),
                   run_name='__main__')
