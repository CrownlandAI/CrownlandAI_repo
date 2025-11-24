#!/usr/bin/env python3
"""Compatibility wrapper to build only the anti-Austrix store."""
from __future__ import annotations

import sys

from scripts.ops.build_faiss import main

if __name__ == "__main__":
    argv = ["--anti-only", "--include-anti-austrix", *sys.argv[1:]]
    sys.exit(main(argv))
