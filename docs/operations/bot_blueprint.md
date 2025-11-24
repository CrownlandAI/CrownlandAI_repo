# Bot Blueprint (SSOT)

The bot blueprint defines the minimum asset set a voice persona needs before it can be shipped. It is the SSOT backing `env/system_map.yaml` and the preflight gate.

## Core (validated) assets

- `prompts_dir`: base folder for all prompt artifacts.
- `*_systemprompt.md`: full system prompt.
- `*_persona_profile.yaml`: persona map (`personas.<name>.{style,...,allow_web_search,voice_id,research_notice,...}`).
- `voice_map.yaml`: mapping from persona → TTS voice ids.
- `hashes.yaml`: sha256 fingerprints for the above files plus `embedding_index.yaml`.
- `embedding_index.yaml`: list of embedding sources.
- `*_embedding_plan.yaml`: structured plan for the embedding build.
- `.status`: MUST be `ready` to be deployable. `draft`/`blocked` keeps it out of prod.

Optional (validated when configured): `data/fallbacks/<slug>/`, `data/preloads/<slug>/`.

## Template extras (recommended)

- `*_anti_austrix_rules.yaml`: CAB/guard-rail rules.
- `system_overlays.yaml`: prompt overlays for specific contexts.

## Template

A starter blueprint lives in `bots/template_bot/`:

```
bots/template_bot/
  .status                # draft → set to ready once hashes + prompts are final
  prompts/
    template_bot_systemprompt.md
    template_bot_persona_profile.yaml
    template_bot_embedding_plan.yaml
    template_bot_anti_austrix_rules.yaml
    system_overlays.yaml
    embedding_index.yaml
    voice_map.yaml
    hashes.yaml          # sha256 placeholders – recompute after editing
```

Copy this folder to `bots/<slug>/`, rename the files to match the slug, fill in content, and regenerate `hashes.yaml`.

## Admin wizard (preferred)

Instead of copying files manually you can use the Django admin wizard at `/admin/server_crownland_site_botbuilder/botblueprintdraft/`:

1. Fill the five sections (Basics → Personas → Prompt/Overlays → Embeddings/Voices → Artefacts) with pasted YAML/Markdown or file uploads.
2. Trigger the action **Blueprint materialisieren**. The wizard writes `bots/<slug>/prompts/*`, sets `.status` to `draft`, calculates `hashes.yaml`, creates `data/fallbacks/<slug>/` + `data/preloads/<slug>/`, and extends `env/system_map.yaml` atomically.
3. Run `scripts/ops/preflight.sh <slug>` once the assets are ready and flip `.status` to `ready` before deployment.

The wizard keeps the existing bot directory intact unless you tick “Overwrite existing”.

## Validation flow

1. Add the bot entry to `env/system_map.yaml` with the mandatory fields plus optional `fallbacks_dir`/`preloads_dir`.
2. Keep `.status` at `draft` while editing. Switch to `ready` only when all assets are in place and hashed.
3. Run `scripts/ops/preflight.sh <bot>` to validate the blueprint (paths, readiness, hash integrity, FAISS store).
4. Deployment is blocked if the blueprint is incomplete or `.status` is not `ready`.
