#!/bin/zsh
set -eu
cd "${0:A:h}"
project_luma="${SAWM_PROJECT_ROOT:-${PWD:h:h}}"
python_luma="${SAWM_SERVER_PYTHON:-$PWD/.venv/bin/python}"
if [[ ! -x "$python_luma" && -z "${SAWM_SERVER_PYTHON:-}" && -x "$project_luma/.venv/bin/python" ]]; then
  python_luma="$project_luma/.venv/bin/python"
fi
if [[ ! -x "$python_luma" ]]; then
  print -u2 "Create the Python environment described in SETUP.md or set SAWM_SERVER_PYTHON."
  exit 1
fi
exec "$python_luma" lancer.py "$@"
