# tiny-video-studio

[视频创作工作流 v4.0](./skills/video-studio/SKILL.md) 供 Claude Code、Codex 和 Antigravity 共用。完整制作按五阶段推进，只改稿、试镜头或查音画同步时，直接从对应阶段开始。

## 五阶段怎么用

| 阶段 | 需要解决的问题 | 按需参考 |
| --- | --- | --- |
| 1 选题与表达意图 | 给谁看，希望观众看懂或感受到什么 | [系列交接](skills/video-studio/methods/project-archive-template.md) |
| 2 美术资产与风格实验 | 哪些原片、图像和声音能支撑表达，哪些事实还要查证 | [风格参考](skills/video-studio/methods/visual-style-catalog.md)、[动作与质感](skills/video-studio/methods/visual-and-motion-deai.md) |
| 3 文案与镜头设计 | 怎样把讲述和画面放在一起，哪些动作要跟随原声 | [口播与改稿](skills/video-studio/methods/hooks-and-deai-baseline.md)、[机位与分镜](skills/video-studio/methods/shared-rules.md) |
| 4 制作与技术检查 | 时间轴、素材和实际导出文件能否对上 | [声音与时序](skills/video-studio/methods/audio.md)、[分镜格式](skills/video-studio/methods/timeline-ir-schema.md) |
| 5 审查与交付 | 实际成片有没有传达最初的意图，哪些地方还需创作者判断 | [镜头复核](skills/video-studio/modules/04-visual-qa-inspector/SKILL.md)、[发布包与复盘](skills/video-studio/methods/release.md) |

从 v3.6 升级时，原六个模块的常用方法已并入入口和参考页。保留镜头复核页的旧路径，其他旧模块路径请改用上表。制作工具按项目选择。改动前保留原版，精确同步依据实际音轨，交付前检查导出文件并审片。

## 快速安装

### 前置依赖与协同技能
- Python 3.10+。镜头复核、封面检查和节奏图等功能需要 Pillow。
- FFmpeg / ffprobe（用于成片质检、响度测量与音效起音检测）
- 按需选用下列协同技能。用 `./install.sh --check-only` 查看本机安装情况。
  - [kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill)
  - [remotion-dev/skills](https://github.com/remotion-dev/skills)（5 个 `remotion-*` 技能）
  - [vibe-motion/skills](https://github.com/vibe-motion/skills)、[vibe-motion/remotion-code-motion-explainer](https://github.com/vibe-motion/remotion-code-motion-explainer)、[vibe-motion/sound](https://github.com/vibe-motion/sound)

### 一键挂载与体检

```bash
git clone https://github.com/TinyNian/tiny-video-studio.git
cd tiny-video-studio
./install.sh

# 后续拉取更新或只查环境与 11 个协同技能是否齐备
./install.sh --check-only
```

默认将 `skills/video-studio` 软链到 `~/.agents/skills/video-studio`（已指向当前仓库时自动复用，不报错），并同步挂载到本机已存在的 Claude Code（`~/.claude/skills/`）、Codex（`~/.codex/skills/`）与 Antigravity（`~/.gemini/antigravity/skills/`）技能目录。传 `--copy` 可改为完整复制安装，传 `--force` 可覆盖旧链接。

> **双目录工作间提示**：如果外层工作间把文档放云盘（如 iCloud/坚果云）、把大文件渲染工程放本机目录（如 `~/Videos/`），请以本机渲染工程目录作为执行校验与快照脚本的根目录，并在该目录下放置（或软链）`SPEC.md`、`timeline.ir.json`、`timing.json` 与 `src/`，避免配置与工程脱节。

## 本地脚本一览

10 个脚本按任务选用。具体参数与退出码见各脚本的 `--help`。支持 `--report-only` 的检查在该模式下只出报告，退出码 0 不能证明检查通过。

| 分类 | 脚本 | 用途 |
|---|---|---|
| 可选文案检查 | `script_deai_gate.py lint` | 检查口播/字幕双轨 AI 腔、句长与气口，读取 `--voice voice.md` 放行词与禁词 |
| 可选文案检查 | `script_deai_gate.py diff` | 改稿保真对比，拦截改超比例、丢数字/专名、反转否定词或删出处 |
| 校验门禁 | `validate_shots.py` | 校验 `timeline.ir.json` 与 `timing.json` 帧连续性、时长对齐、字幕无标点与字级时间戳，每镜是否声明画面主体、登记的素材文件在不在、纯文字镜头时长是否超过 30%，并提醒单镜过长（>15s）与镜头密度过低，`--snapshot` 过闸自动存档 |
| 校验门禁 | `qa_gate.py` | 成片硬检（响度/真峰值/黑场/静帧/静音/像素格式/高静止伪动效拦截）并生成联系表、开场条、切点波形条、`rhythm-barcode.jpg` 与 `motion-strips/*.jpg` |
| 镜头复核 | `review_shots.py` | 按镜头、触发词、帧区间或复用素材抽帧，可核对字幕与快照 |
| 版本保护 | `state_snapshot.py` | 对状态文件与源码执行 `save / list / rollback`；回滚前自动保护当前现场，不删快照外文件 |
| 提速工具 | `visual_deai_lint.py` | 渲染前静态扫描 `Math.random()`、无 `seed` 噪点、无参默认 `spring()`、直角白底文字卡、1%–4% 缓慢微缩放与常见 AI 模板套路，支持 `SPEC.md` `allow:` 放行 |
| 提速工具 | `script_deai_gate.py hook` | 硬检开场钩子字数、估算时长与禁词 |
| 提速工具 | `package_lint.py` | 多平台标题字数、折叠线截断与标题/封面去复读检查 |
| 提速工具 | `align_vo_subtitles.py` | 按 TTS 词句时间戳将配音与字幕精准对齐，生成字幕时间轴 |
| 提速工具 | `retention_align.py` | 将平台留存曲线 CSV 对齐 SRT 字幕，定位掉人台词 |
| 提速工具 | `sfx_attack.py` | 测量音效起音时间（峰值下 30 dB），换算准确落点时刻 |

运行自动测试可用 `python3 -B -m unittest discover -s skills/video-studio/evals`。另有[选路用例](skills/video-studio/evals/trigger_cases.json)供逐条核对。

## 任选示例项目中的检查

```bash
cd examples/minimal-project

# 1. 文案去 AI 味检查（读本地 voice.md 放行词）
python3 ../../skills/video-studio/scripts/script_deai_gate.py lint sample_script.md --track spoken --voice voice.md

# 2. 检查分镜与音轨时钟，通过后保留快照
python3 ../../skills/video-studio/scripts/validate_shots.py timeline.ir.json --timing timing.json --snapshot

# 3. 列出状态快照
python3 ../../skills/video-studio/scripts/state_snapshot.py list --project .

# 4. 渲染前视觉与动效静态自检（读 SPEC.md allow: 放行）
python3 ../../skills/video-studio/scripts/visual_deai_lint.py . --spec SPEC.md
```

## 相关项目

- [tiny-ui-studio](https://github.com/TinyNian/tiny-ui-studio)：面向 Coding Agent 的轻量 UI/UX 与视觉设计工作流（74 行主规则、按需参考工具箱与真机体检脚本）。

## License

[MIT](./LICENSE) © 2026 TinyNian
