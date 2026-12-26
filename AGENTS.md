# AIMLJourney projects

Public, runnable Python projects for a 40-week AI engineering and architecture course. Learners run every project offline on a laptop, then change it. Read [CONTRIBUTING.md](CONTRIBUTING.md) before editing: it holds the project contract that `tools/validate.py` enforces.

## Layout

- `projects/week-NN-slug/` is one self-contained project: `project.json`, `README.md`, a package named `wNN_name`, `fixtures/`, `expected/demo.txt` and `tests/`. Projects never import each other.
- `catalog.json`, `pyrightconfig.json` and the index in `README.md` are generated. Run `uv run python tools/catalog.py --write` after changing a `project.json`.
- `low-code/week-NN-slug/` is a separate track of labs without Python. Read [low-code/CONTRIBUTING.md](low-code/CONTRIBUTING.md). `tools/low_code.py` checks it and generates `low-code/catalog.json` and its index.
- `tools/check.sh` runs everything CI runs for the Python projects. For the low-code track, CI runs `low-code/tests/test_lab.sh` and `tools/low_code.py`. `uv run python tools/validate.py week-07` checks one week.

## Rules

- Python 3.12, `uv`, the locked dependencies in `pyproject.toml`. Discuss a new dependency before adding it.
- Baselines run offline without keys, accounts or paid services. The validator blocks the network.
- Use synthetic data only. Never add real customer data, credentials, private course material, personal schedules or proprietary code.
- Never provision cloud resources from this repository. Cloud steps are optional reading with cost and privacy warnings.
- Report measurements honestly. Label simulated numbers as simulated in the code, the output and the README.
- Do not delete, skip or loosen a test to make it pass. Fix the cause.
- Review changed `expected/demo.txt` files line by line. They are part of the lesson.

## Shared agent coordination

Agents working in the maintainer's portfolio claim tasks in the local engineering harness with repository ID `aimljourney-projects` and `harness-manifest.json`. Use one worktree and branch per task, own only the weeks in that task, and leave generated files to the lead, who regenerates them when integrating.
