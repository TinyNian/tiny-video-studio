#!/usr/bin/env bash
set -euo pipefail

# 将 skills/video-studio 安装到 ~/.agents/skills/video-studio，并软链到本机已安装的 Coding Agent 技能目录。
# 用法：./install.sh [--copy]

MODE="symlink"
if [[ "${1:-}" == "--copy" ]]; then
  MODE="copy"
fi

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC="$REPO_DIR/skills/video-studio"
CANONICAL_DIR="$HOME/.agents/skills"
CANONICAL_DST="$CANONICAL_DIR/video-studio"

mkdir -p "$CANONICAL_DIR"
if [[ -e "$CANONICAL_DST" || -L "$CANONICAL_DST" ]]; then
  echo "[skip] 已存在 $CANONICAL_DST，如需覆盖请先手动移走后再运行。"
  exit 1
fi

if [[ "$MODE" == "copy" ]]; then
  cp -R "$SRC" "$CANONICAL_DST"
  echo "[ok] 已复制安装至 $CANONICAL_DST"
else
  ln -s "$SRC" "$CANONICAL_DST"
  echo "[ok] 已软链安装至 $CANONICAL_DST -> $SRC"
fi

link_if_parent_exists() {
  local parent="$1"
  local target="$parent/video-studio"
  if [[ -d "$parent" ]]; then
    if [[ -e "$target" || -L "$target" ]]; then
      echo "[skip] 已存在 $target"
    else
      ln -s "$CANONICAL_DST" "$target"
      echo "[ok] 已挂载 $target -> $CANONICAL_DST"
    fi
  fi
}

link_if_parent_exists "$HOME/.claude/skills"
link_if_parent_exists "$HOME/.codex/skills"
link_if_parent_exists "$HOME/.gemini/antigravity/skills"

echo "安装完成。可在任意视频项目目录下调用：python3 ~/.agents/skills/video-studio/scripts/qa_gate.py --help"
