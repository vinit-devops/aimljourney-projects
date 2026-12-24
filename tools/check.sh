#!/bin/sh
# Everything CI runs. Installs the locked environment first; the checks themselves are offline.
set -eu
cd "$(dirname "$0")/.."
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run python tools/catalog.py ${COMPLETE:+--complete}
uv run pyright
uv run python tools/validate.py "$@"
