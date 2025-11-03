"""
Convenience re-export layer for the reorganised script packages.

`backend` modules import `scripts.log_session` directly, so we keep a thin
compatibility bridge in place while moving the concrete implementation into
`scripts/ops/log_session.py`. Additional operational helpers can continue to
live under `scripts.ops` without breaking existing imports.
"""

from .ops import log_session as log_session  # re-export for backwards compatibility

__all__ = ["log_session"]
