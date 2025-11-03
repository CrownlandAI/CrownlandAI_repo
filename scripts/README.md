# Scripts Directory

The `scripts/` tree is split by purpose so operational tooling and developer
helpers stay discoverable:

- `scripts/ops/` – production-facing tasks. Includes the systemd preflight
  gate (`preflight.sh`), telemetry logger (`log_session.py`), FAISS/embedding
  builders (`build_faiss_*.py`), ElevenLabs asset generators, and the AZM
  watchdog utilities. These scripts assume access to real credentials and
  production paths.
- `scripts/dev/` – local inspection helpers. Useful for debugging FastAPI
  routes (`debug_routes.py`), verifying core endpoints (`verify_all.py`), or
  reviewing JSONL session logs (`analyse_full.py`).

Typical invocations:

- Verify bot assets before starting a service:
  `bash scripts/ops/preflight.sh thevoice`
- Record JSONL telemetry during manual tests:
  `python3 scripts/ops/log_session.py thevoice`
- Inspect session transcripts after a batch run:
  `python3 scripts/dev/analyse_full.py`

For backwards compatibility, `backend` modules that import
`scripts.log_session` keep working via a small bridge inside
`scripts/__init__.py`.
