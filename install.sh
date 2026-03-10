#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_ZSHRC="${ZSHRC_PATH:-$HOME/.zshrc}"
MARKER_START="# >>> ai-project-bundle >>>"
MARKER_END="# <<< ai-project-bundle <<<"

read -r -d '' BLOCK <<EOF || true
$MARKER_START
function bundleclip_copy_to_clipboard() {
  local input_file="\$1"
  if command -v pbcopy >/dev/null 2>&1 && pbcopy < "\$input_file"; then
    return 0
  fi
  if command -v wl-copy >/dev/null 2>&1 && wl-copy < "\$input_file"; then
    return 0
  fi
  if command -v xclip >/dev/null 2>&1 && xclip -selection clipboard < "\$input_file"; then
    return 0
  fi
  if command -v xsel >/dev/null 2>&1 && xsel --clipboard --input < "\$input_file"; then
    return 0
  fi
  return 1
}

function bundleclip() {
  local target="\${1:-.}"
  local abs_target="\${target:A}"
  local base="\${abs_target:t}"
  local output="\${2:-/tmp/\${base}-bundle.txt}"
  python3 "$SCRIPT_DIR/project_text_bundle.py" "\$abs_target" --output "\$output" || return
  if bundleclip_copy_to_clipboard "\$output"; then
    printf '\\a'
    echo "Bundled \$abs_target -> \$output and copied to clipboard"
  else
    printf '\\a'
    echo "Bundled \$abs_target -> \$output, but no working clipboard command was found" >&2
    return 1
  fi
}

alias aibundle='bundleclip'
$MARKER_END
EOF

mkdir -p "$(dirname "$TARGET_ZSHRC")"
touch "$TARGET_ZSHRC"

if grep -Fq "$MARKER_START" "$TARGET_ZSHRC" || grep -Fq "function bundleclip() {" "$TARGET_ZSHRC"; then
  echo "bundleclip already exists in $TARGET_ZSHRC; leaving it unchanged"
  exit 0
fi

printf "\n%s\n" "$BLOCK" >> "$TARGET_ZSHRC"
echo "Installed bundleclip into $TARGET_ZSHRC"
echo "Run: source \"$TARGET_ZSHRC\""
