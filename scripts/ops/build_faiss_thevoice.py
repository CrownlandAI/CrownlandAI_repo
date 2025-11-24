#!/usr/bin/env python3
"""Compatibility wrapper for thevoice FAISS builder."""
from __future__ import annotations

import sys

from scripts.ops.build_faiss import main

if __name__ == "__main__":
    argv = ["--bot", "thevoice", *sys.argv[1:]]
    sys.exit(main(argv))
