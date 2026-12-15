#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS_SRC="${SCRIPT_DIR}/skills"

TARGETS=(
  "${HOME}/.gemini/config/skills"
  "${HOME}/.agents/skills"
  "${HOME}/.codex/skills"
  "${HOME}/.claude/skills"
)

# Also sync into T3 Antigravity user skill directories if present
for t3_cfg in "${HOME}"/.t3/userdata/providers/antigravity/*/config/skills; do
  [ -d "${t3_cfg}" ] && TARGETS+=("${t3_cfg}")
done

for skill_dir in "${SKILLS_SRC}"/*; do
  [ -d "${skill_dir}" ] || continue
  skill_name="$(basename "${skill_dir}")"
  for target_root in "${TARGETS[@]}"; do
    mkdir -p "${target_root}"
    rm -rf "${target_root:?}/${skill_name}"
    cp -R "${skill_dir}" "${target_root}/${skill_name}"
    echo "Installed ${skill_name} -> ${target_root}/${skill_name}"
  done
done

echo "Done! All skills in easyeda-pro-skills have been installed globally."
