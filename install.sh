#!/usr/bin/env bash
# Copies the framework into a git repository. Never overwrites an existing file.
# Usage: bash install.sh /path/to/target-repo
# Then continue with IMPLEMENTATION.md, Phase 2, step 2.
set -euo pipefail

FRAMEWORK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="$(git -C "${1:?usage: bash install.sh /path/to/target-repo}" rev-parse --show-toplevel 2>/dev/null)" || {
  echo "error: $1 is not inside a git repository" >&2
  exit 1
}

skipped=0

copy_file() {
  local src="$1" dst="$2"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    echo "SKIP (exists): ${dst#"$TARGET"/}"
    skipped=$((skipped + 1))
  else
    mkdir -p "$(dirname "$dst")"
    cp "$src" "$dst"
    echo "ADD: ${dst#"$TARGET"/}"
  fi
}

# 1. Template files land at the same relative path in the target.
while IFS= read -r -d '' src; do
  copy_file "$src" "$TARGET/${src#"$FRAMEWORK_DIR/template/"}"
done < <(find "$FRAMEWORK_DIR/template" -type f ! -name '.DS_Store' -print0 | sort -z)

# Claude Code settings are kept in snippets/ (some tools refuse to write .claude/ paths) and land in .claude/.
copy_file "$FRAMEWORK_DIR/snippets/claude-settings.json" "$TARGET/.claude/settings.json"

# 2. Skills: the real copy in .agents/skills (read by Codex), a symlink in .claude/skills (read by Claude Code).
for skill in "$FRAMEWORK_DIR"/skills/*/; do
  name="$(basename "$skill")"
  if [ -e "$TARGET/.agents/skills/$name" ]; then
    echo "SKIP (exists): .agents/skills/$name"
    skipped=$((skipped + 1))
  else
    mkdir -p "$TARGET/.agents/skills"
    cp -R "$skill" "$TARGET/.agents/skills/$name"
    find "$TARGET/.agents/skills/$name" -name .DS_Store -delete
    echo "ADD: .agents/skills/$name"
  fi
  if [ -e "$TARGET/.claude/skills/$name" ] || [ -L "$TARGET/.claude/skills/$name" ]; then
    echo "SKIP (exists): .claude/skills/$name"
    skipped=$((skipped + 1))
  else
    mkdir -p "$TARGET/.claude/skills"
    ln -s "../../.agents/skills/$name" "$TARGET/.claude/skills/$name"
    echo "LINK: .claude/skills/$name -> ../../.agents/skills/$name"
  fi
done

chmod +x "$TARGET"/scripts/ai/*.py 2>/dev/null || true

# 3. Keep local state and bytecode out of git.
touch "$TARGET/.gitignore"
for pattern in ".ai/.state/" "__pycache__/"; do
  if ! grep -qxF "$pattern" "$TARGET/.gitignore"; then
    echo "$pattern" >> "$TARGET/.gitignore"
    echo "GITIGNORE: $pattern"
  fi
done

echo
if [ "$skipped" -gt 0 ]; then
  echo "$skipped item(s) already existed and were left untouched; merge them as IMPLEMENTATION.md (Phase 2) describes."
fi
echo "Done. Continue with IMPLEMENTATION.md, Phase 2, step 2."
