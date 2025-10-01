# Legacy quarantine

The following modules were moved here because they are deprecated or superseded
by the current runtime. Keeping them out of the import path reduces confusion
and avoids accidental use during deployment:

- backend/api/thevoice/routes.py — older router scaffold; superseded by
  `backend/api/thevoice/__init__.py` and the WebSocket routers.
- backend/api/thevoice/tts_elevenlabs.py — old TTS wrappers; core TTS lives in
  `backend/core/tts.py` now.
- backend/api/thevoice/wa_audio.py — older audio streaming integration; not
  used by the current pipeline.
- backend/api/thevoice/models.py — duplicate types; authoritative contracts are
  defined in `backend/core/contracts.py`.
- scripts/verify_bot.py — targets legacy endpoints/handshakes; keep for
  reference. If you still need a smoke test, update it to use
  `/api/thevoice/*` and the current WS handshake.

Nothing in the active code imports these files. If you need to resurrect any
piece, copy it back into place deliberately and adjust imports explicitly.

