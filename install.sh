#!/usr/bin/env bash
set -euo pipefail

# 将 skills/video-studio 安装到 ~/.agents/skills/video-studio，挂载到本机已安装的 Coding Agent 技能目录，
# 并执行基础环境与 11 个协同技能体检。
#
# 用法：
#   ./install.sh                # 软链安装（已指向当前仓库时自动复用）并体检
#   ./install.sh --copy         # 复制安装并体检
#   ./install.sh --force        # 覆盖已存在的旧软链/目录并体检
#   ./install.sh --check-only   # 只做环境与协同技能体检，不改动安装目录

MODE="symlink"
FORCE=0
CHECK_ONLY=0

for arg in "$@"; do
  case "$arg" in
    --copy) MODE="copy" ;;
    --force) FORCE=1 ;;
    --check-only) CHECK_ONLY=1 ;;
    -h|--help)
      sed -n '4,12p' "$0"
      exit 0
      ;;
    *)
      echo "[error] 未知参数：$arg（支持 --copy / --force / --check-only）" >&2
      exit 2
      ;;
  esac
done

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC="$REPO_DIR/skills/video-studio"
CANONICAL_DIR="$HOME/.agents/skills"
CANONICAL_DST="$CANONICAL_DIR/video-studio"

install_main_skill() {
  mkdir -p "$CANONICAL_DIR"
  if [[ -L "$CANONICAL_DST" ]]; then
    local existing_target
    existing_target="$(readlink "$CANONICAL_DST")"
    if [[ "$existing_target" == "$SRC" && "$MODE" == "symlink" && "$FORCE" -eq 0 ]]; then
      echo "[ok] 已存在正确软链 $CANONICAL_DST -> $SRC"
    elif [[ "$FORCE" -eq 1 ]]; then
      rm -f "$CANONICAL_DST"
      if [[ "$MODE" == "copy" ]]; then
        cp -R "$SRC" "$CANONICAL_DST"
        echo "[ok] 已覆盖复制安装至 $CANONICAL_DST"
      else
        ln -s "$SRC" "$CANONICAL_DST"
        echo "[ok] 已覆盖软链安装至 $CANONICAL_DST -> $SRC"
      fi
    else
      echo "[skip] 已存在软链 $CANONICAL_DST -> $existing_target（如需覆盖请加 --force）"
      exit 1
    fi
  elif [[ -e "$CANONICAL_DST" ]]; then
    if [[ "$FORCE" -eq 1 ]]; then
      rm -rf "$CANONICAL_DST"
      if [[ "$MODE" == "copy" ]]; then
        cp -R "$SRC" "$CANONICAL_DST"
        echo "[ok] 已覆盖复制安装至 $CANONICAL_DST"
      else
        ln -s "$SRC" "$CANONICAL_DST"
        echo "[ok] 已覆盖软链安装至 $CANONICAL_DST -> $SRC"
      fi
    else
      echo "[skip] 已存在 $CANONICAL_DST（如需覆盖请加 --force）"
      exit 1
    fi
  else
    if [[ "$MODE" == "copy" ]]; then
      cp -R "$SRC" "$CANONICAL_DST"
      echo "[ok] 已复制安装至 $CANONICAL_DST"
    else
      ln -s "$SRC" "$CANONICAL_DST"
      echo "[ok] 已软链安装至 $CANONICAL_DST -> $SRC"
    fi
  fi
}

link_if_parent_exists() {
  local parent="$1"
  local target="$parent/video-studio"
  if [[ -d "$parent" ]]; then
    if [[ -L "$target" && "$(readlink "$target")" == "$CANONICAL_DST" ]]; then
      echo "[ok] 已挂载 $target -> $CANONICAL_DST"
    elif [[ -e "$target" || -L "$target" ]]; then
      if [[ "$FORCE" -eq 1 ]]; then
        rm -rf "$target"
        ln -s "$CANONICAL_DST" "$target"
        echo "[ok] 已覆盖挂载 $target -> $CANONICAL_DST"
      else
        echo "[skip] 已存在 $target"
      fi
    else
      ln -s "$CANONICAL_DST" "$target"
      echo "[ok] 已挂载 $target -> $CANONICAL_DST"
    fi
  fi
}

run_health_check() {
  echo ""
  echo "=== 环境与协同技能体检 ==="

  local missing_core=0
  local missing_ffmpeg_skill=0
  local missing_remotion_skills=0
  local missing_vibe_skills=0
  local missing_explainer=0
  local missing_sound=0
  local missing_pillow=0

  # 1. 基础运行时
  if command -v python3 >/dev/null 2>&1; then
    local py_ver
    py_ver="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
      echo "[ok] python3 $py_ver"
    else
      echo "[miss] python3 $py_ver（需要 >= 3.10）"
      missing_core=1
    fi
  else
    echo "[miss] python3（需要 >= 3.10）"
    missing_core=1
  fi

  if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    echo "[ok] ffmpeg / ffprobe"
  else
    echo "[miss] ffmpeg / ffprobe（配音混音与 qa_gate 必需）"
    missing_core=1
  fi

  if python3 -c 'import PIL' >/dev/null 2>&1; then
    echo "[ok] Python Pillow（支持证据图时间码与 rhythm-barcode.jpg）"
  else
    echo "[warn] 缺少 Python Pillow（qa_gate 无法生成 rhythm-barcode.jpg 和帧时间码，建议 pip3 install pillow）"
    missing_pillow=1
  fi

  if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
    echo "[ok] node $(node -v) / npm"
  else
    echo "[warn] 缺少 node / npm（Remotion 渲染必需）"
  fi

  # 2. 公开协同技能（SKILL.md 第五节）
  check_skill() {
    local name="$1"
    local group="$2"
    if [[ -d "$CANONICAL_DIR/$name" || -L "$CANONICAL_DIR/$name" ]]; then
      echo "[ok] 协同技能 $name"
    else
      echo "[warn] 缺少协同技能 $name"
      case "$group" in
        ffmpeg) missing_ffmpeg_skill=1 ;;
        remotion) missing_remotion_skills=1 ;;
        vibe) missing_vibe_skills=1 ;;
        explainer) missing_explainer=1 ;;
        sound) missing_sound=1 ;;
      esac
    fi
  }

  check_skill "ffmpeg-skill" "ffmpeg"
  for s in remotion-best-practices remotion-markup remotion-captions remotion-render remotion-multimedia; do
    check_skill "$s" "remotion"
  done
  for s in disney-animation-rule-skill 3d-chladni-render pixel2motion; do
    check_skill "$s" "vibe"
  done
  check_skill "remotion-code-motion-explainer" "explainer"
  check_skill "sound" "sound"

  # 3. 可选凭据类工具
  if command -v arkcli >/dev/null 2>&1; then
    echo "[ok] 可选工具 arkcli（豆包 TTS 字级时间戳；也可生成图片和视频素材）"
  else
    echo "[info] 未安装 arkcli（豆包 TTS）。若改用其他 TTS，仍需提供字级时间戳配合 align_vo_subtitles.py，避免播音腔与手工估时"
  fi

  if [[ -d "$CANONICAL_DIR/workrally" || -L "$CANONICAL_DIR/workrally" ]] || command -v workrally >/dev/null 2>&1; then
    echo "[ok] 可选工具 workrally（高精度 3D 资产生成）"
  else
    echo "[info] 未安装 workrally（仅 3D 实物拆解项目需要）"
  fi

  # 4. 缺失项一键补装命令
  if [[ "$missing_core" -eq 1 || "$missing_pillow" -eq 1 || "$missing_ffmpeg_skill" -eq 1 || "$missing_remotion_skills" -eq 1 || "$missing_vibe_skills" -eq 1 || "$missing_explainer" -eq 1 || "$missing_sound" -eq 1 ]]; then
    echo ""
    echo "=== 建议补装命令（按需复制执行） ==="
    if [[ "$missing_core" -eq 1 ]]; then
      echo "# 基础工具（macOS Homebrew 示例）"
      echo "brew install ffmpeg python@3.12"
    fi
    if [[ "$missing_pillow" -eq 1 ]]; then
      echo "python3 -m pip install pillow"
    fi
    if [[ "$missing_ffmpeg_skill" -eq 1 ]]; then
      echo "# 音视频混音与增强质检（缺少会跳过闪帧/数字爆断/首帧纯色检查）"
      echo "git clone https://github.com/kajisho5/ffmpeg-skill.git ~/tools/ffmpeg-skill && ln -s ~/tools/ffmpeg-skill ~/.agents/skills/ffmpeg-skill"
    fi
    if [[ "$missing_remotion_skills" -eq 1 ]]; then
      echo "# Remotion 官方 5 项技能（缺少易退化成静态卡片排版）"
      echo "git clone https://github.com/remotion-dev/skills.git ~/tools/remotion-skills"
      echo "for s in remotion-best-practices remotion-markup remotion-captions remotion-render remotion-multimedia; do ln -s ~/tools/remotion-skills/skills/\$s ~/.agents/skills/\$s; done"
    fi
    if [[ "$missing_vibe_skills" -eq 1 ]]; then
      echo "# 动效与视觉技能（Disney 12 原则 / 3D 粒子 / 像素动效）"
      echo "git clone https://github.com/vibe-motion/skills.git ~/tools/vibe-motion-skills"
      echo "for s in disney-animation-rule-skill 3d-chladni-render pixel2motion; do ln -s ~/tools/vibe-motion-skills/\$s ~/.agents/skills/\$s; done"
    fi
    if [[ "$missing_explainer" -eq 1 ]]; then
      echo "# Remotion 机制讲解动效技能"
      echo "git clone https://github.com/vibe-motion/remotion-code-motion-explainer.git ~/tools/remotion-code-motion-explainer && ln -s ~/tools/remotion-code-motion-explainer ~/.agents/skills/remotion-code-motion-explainer"
    fi
    if [[ "$missing_sound" -eq 1 ]]; then
      echo "# Freesound CC0 真实音效检索（避免用正弦波合成廉价音效）"
      echo "git clone https://github.com/vibe-motion/sound.git ~/tools/vibe-motion-sound && ln -s ~/tools/vibe-motion-sound ~/.agents/skills/sound"
    fi
  else
    echo ""
    echo "[ok] 基础环境与公开协同技能已全部就绪。"
  fi
}

if [[ "$CHECK_ONLY" -eq 0 ]]; then
  install_main_skill
  link_if_parent_exists "$HOME/.claude/skills"
  link_if_parent_exists "$HOME/.codex/skills"
  link_if_parent_exists "$HOME/.gemini/antigravity/skills"
fi

run_health_check

if [[ "$CHECK_ONLY" -eq 0 ]]; then
  echo ""
  echo "安装完成。可在任意视频项目目录下调用：python3 ~/.agents/skills/video-studio/scripts/qa_gate.py --help"
fi
