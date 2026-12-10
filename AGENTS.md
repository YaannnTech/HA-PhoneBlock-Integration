# Repository rules

- Integration code belongs in `custom_components/phoneblock/`; tests belong
  in `tests/`. The bundled card uses plain JavaScript without a build step.
- Keep the manifest version and `CHANGELOG.md` in sync for releases.
  Publishing a release runs the release workflow, which attaches
  `phoneblock.zip` (HACS needs it). If the run fails, rerun it with
  `workflow_dispatch` and the tag.
- Run `.venv/bin/pytest`, `.venv314/bin/pytest`, `node tests/test_card.cjs`,
  `~/.local/bin/ruff check .`,
  `~/.local/bin/ruff format --check .`, and actionlint on the workflow.
- Do not call phoneblock.net from the integration or its tests.
- Firmware sources are GPL-3.0; do not copy firmware code into this MIT repo.
- For card-only development changes, reload the integration (the card URL
  uses a content hash); Python changes need a Home Assistant restart.
