# Compiled Artifacts (Grant Intake Pilot)

compiled_artifact_version: 1.9

This directory contains normalized, structured representations
derived from raw source texts in _sources/.

Rules:
- Compiled artifacts must be reproducible from declared sources.
- No interpretation beyond explicit normalization.
- Each compiled artifact references its source(s) and hash.
- Changes in sources require re-compilation.

This layer prepares artifacts for deterministic execution
without embedding decision logic.
