#!/bin/zsh
set -eu
cd "${0:A:h}"
python="${SAWM_SERVER_PYTHON:-$PWD/.venv/bin/python}"
if [[ ! -x "$python" && -z "${SAWM_SERVER_PYTHON:-}" && -n "${SAWM_PROJECT_ROOT:-}" ]]; then
  python="$SAWM_PROJECT_ROOT/.venv/bin/python"
fi
if [[ ! -x "$python" ]]; then
  print -u2 "Python du serveur introuvable. Créez .venv dans le dépôt ou définissez SAWM_SERVER_PYTHON."
  exit 1
fi
exec "$python" lancer.py "$@"
