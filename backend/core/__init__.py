"""
Core backend namespace for persona dialogue services.

The module intentionally exposes the most commonly used subpackages so
call sites can import ``backend.core.llm`` or ``backend.core.persona``
without having to drill into the filesystem structure.
"""

__all__ = [
    "asr",
    "guards",
    "llm",
    "persona",
    "tts",
]
