# Legacy Compatibility Stub

The historical implementation has been moved to `archive/legacy/` to keep the
active deployment footprint slim. This directory only provides a namespace
shim so `import legacy.*` continues to work for tooling that still depends on
the archived modules.

For maintenance or deep dives into the legacy stack, work directly inside
`archive/legacy/`. New features and production deployments should exclusively
use the current code paths under `backend/` and `server/`.
