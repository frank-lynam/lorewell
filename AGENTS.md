# Working on lorewell

- **Setting it up at a site** (not changing the code): follow `docs/RUNBOOK.md`.
- **Finding your way:** `grep -n '^# ----' lorewell.py` lists its sections (format, compile, lookup, stores,
  notes, living, log, install, build, review, workspace, code, mcp, command line); the map near the top says what each holds. Keep the
  map in step.
- **One file, standard library only:** `lorewell.py`, Python 3.9+ (no `match`, no `X | Y` outside
  annotations, no f-string quote nesting from 3.12). The same file is copied into every installed skill as
  `lore.py`, so the lookup side must never need anything but the standard library and the lore beside it.
  The build pipeline calls a model over HTTP with urllib, as hobkin does; no SDKs.
- **Claude Code compatibility is a design rule.** An installed lore is a plain skill folder: `SKILL.md` with
  `name` and `description` in YAML front matter (the description quoted: it contains colons), `lore.py`, the
  `.lore.db`. Nothing hobkin-specific in it; hobkin reads the same format.
- **Lores are built artifacts.** A schema change bumps `SCHEMA_VERSION`, and lores of another version are
  rebuilt from their pack source, never converted. No migration code.
- **A lore is read-only at lookup time.** What agents learn goes in the notes file beside it
  (`NAME.notes.db`), which a reinstall or rebuild never touches.
- **Files agents keep (notes, living lores, logs) are Stores:** one base for opening, schema, owner-only mode and
  redaction. A new kind builds on it; it doesn't get its own copy. A log is append-only (the database refuses
  changes), and its `query` stays read-only (`mode=ro` and an authorizer that allows only reading).
- **`code` never asks a model and never runs the code.** What it knows of a language is data (`--patterns`);
  nothing about a customer, site or platform goes in `lorewell.py`.
- **Output is bounded.** Every lookup command prints a short, paged answer; nothing dumps a whole table.
- **build never runs an operation.** For `--tool`, only help requests run (`safe_help` decides, in plain
  code, never the model), always without stdin. Keep it that way.
- **The workspace never overwrites silently.** A pull leaves files changed here alone; a deploy compares the
  database's copy with the pulled one first and stops on a difference. Commands are split into words before
  values are filled in (`Workspace.argv`), secrets come only from the environment and are masked
  (`Workspace.mask`). Every operation's command is checked by `check_operations` (compile, review, use).
- **A lore is one file.** Helper files (`files/` in a pack source) are stored inside it (meta `files`) and
  written to the skill folder on install, never outside it. A check harness reaches them through `{pack}`; exit
  77 means "can't check here" (unchecked, never failed).
- **People's work outlives a rebuild:** entries without a review record (written by hand) or accepted, edited
  or rejected in review are kept by `build` (`by_hand`).
- **Every model answer is recorded** (`Model.ask`, `.build/answers/`): a rebuild only asks what changed.
- **Tests:** `python3 -m unittest discover -v tests` (they compile `packs/jq` and run its examples through jq
  when it's installed; `tests/fake_model.py` stands in for a model, `tests/fakeps.py` for a PeopleSoft-style
  CLI over a fake database). No test needs the network or a real model. Add a test for every behaviour you
  change.
- **Not hobkin-dependent, but designed for it.** An installed lore is a standard skill folder any skill-reading
  agent uses; `install` goes to the agent that's here (hobkin first, then Claude Code) unless told. Nothing in a
  lore or the lookup side may need hobkin.
- GitHub: `frank-lynam/lorewell` (remote `origin` uses the `github-lorewell` SSH alias). Commit and push
  finished work. PyPI name `lorewell`; calendar versions (`YYYY.M.D`, then `.1`).
