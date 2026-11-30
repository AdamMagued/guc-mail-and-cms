#!/bin/sh
cd "$(dirname "$0")" || exit 1
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
if ! command -v uv >/dev/null 2>&1; then
  printf '%s\n' 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ and reopen this installer.'
  exit 1
fi
uv run --locked setup_local.py "$@"
