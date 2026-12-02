#!/bin/sh
# Install doppel from this repository. Usage:
#   curl -fsSL https://raw.githubusercontent.com/yc9954/doppel/main/install.sh | sh
# or, inside a checkout:  ./install.sh
set -e
REPO="${DOPPEL_REPO:-git+https://github.com/yc9954/doppel.git}"
[ -f "./pyproject.toml" ] && grep -q '^name = "doppel"' ./pyproject.toml && REPO="."
if command -v uv >/dev/null 2>&1; then
  uv tool install --force "$REPO"
elif command -v pipx >/dev/null 2>&1; then
  pipx install --force "$REPO"
else
  python3 -m pip install --user --upgrade "$REPO"
fi
echo
echo "Installed. Next:"
echo "  doppel init      # who you are, which folders to read"
echo "  doppel build     # scan, collect, structure"
echo "  doppel ask \"what are you working on?\""
