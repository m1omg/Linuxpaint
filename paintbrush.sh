#!/bin/sh
# Run Paintbrush straight from this folder.
HERE=$(dirname "$(readlink -f "$0")")
PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m paintbrush "$@"
