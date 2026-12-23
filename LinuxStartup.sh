#!/usr/bin/env bash
# Start Titans Shell from its virtual environment (create it with ArchModuleInstall.sh).
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    printf 'Titans is not installed yet. Run: bash ArchModuleInstall.sh\n' >&2
    exit 1
fi
exec .venv/bin/python shell.py "$@"
