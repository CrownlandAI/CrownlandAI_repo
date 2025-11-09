"""
Compatibility shim for the archived legacy stack.

Historical modules now live under ``archive/legacy`` so they stay out of the
active deployment footprint. Importers that still rely on ``legacy.*`` can
continue to resolve modules transparently via this namespace package.
"""
from __future__ import annotations

import sys
from pathlib import Path

_ARCHIVE_ROOT = Path(__file__).resolve().parent.parent / "archive" / "legacy"

if not _ARCHIVE_ROOT.exists():
    # Fail loudly so callers know the archive is unavailable instead of
    # silently importing the wrong package.
    raise ImportError("legacy archive missing – expected archive/legacy/")

# Point the package search path at the archived implementation so
# importlib finds the historical modules under archive/legacy/.
__path__ = [str(_ARCHIVE_ROOT)]
# Mirror the old __file__ for code that resolves resources relative to the
# package root.
__file__ = str(_ARCHIVE_ROOT / "__init__.py")

# Keep top-level legacy modules (e.g. agent.*, backend.*) importable for tooling
# that still references them without the ``legacy.`` prefix.
_archive_str = str(_ARCHIVE_ROOT)
if _archive_str not in sys.path:
    sys.path.append(_archive_str)
