#!/bin/sh
# Instala as travas da main neste clone (uma vez por clone, junto com `uv run pre-commit install`).
set -e
raiz=$(git rev-parse --show-toplevel)
hooks=$(git rev-parse --git-path hooks)
for h in reference-transaction pre-push; do
    install -m 755 "$raiz/scripts/git-hooks/$h" "$hooks/$h"
done
echo "travas da main instaladas em $hooks"
