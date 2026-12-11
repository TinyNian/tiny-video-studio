# tiny-video-studio

一套面向 Coding Agent（Claude Code / Codex / Antigravity 等）的**全流程视频创作工作流与确定性门禁脚本库（v3.6）**，覆盖立项建档、文案去 AI 味、配音混音、分镜动效、成片质检与多平台发包复盘。

核心设计哲学遵循 **State over Action**：确定性脚本只守住客观底线（校验门禁）与安全兜底（改前快照、一键回滚），其余视觉与动效实现空间完全交还给模型与创作者，不拿预定义动作列表锁死能力上限，也不对项目视觉风格设限。

## 核心特点

- **薄主控路由 + 6 位按需加载专家**：拆分为立项档案（00）、叙事与去 AI 味脚本（01）、配音与音效（03）、分镜与动效（02）、独立成片质检（04）、发布与复盘（05），按阶段加载 1 到 2 个模块，不塞爆上下文。
- **文本两阶段去 AI 味**：起稿阶段只守单线因果与红线，成稿后交独立上下文二审配合 `voice.md`（创作者口语档案优先级高于通用规则）与 `script_deai_gate.py`（支持双轨口播/字幕表格、5 轴防改反保真与数字/否定词防删改）。
- **视觉与动效去 AI 味**：提供 [visual-and-motion-deai.md](./skills/video-studio/methods/visual-and-motion-deai.md) 工程基线（拆轨阻尼配方、混合帧率、表面肌理与纯 RGB 物理胶水层、Pass 1 前置 3 静态锚点帧 + 短样片止损），并附可拓展的 [visual-style-catalog.md](./skills/video-studio/methods/visual-style-catalog.md)（仅作启发参考，项目 `SPEC.md` 永远拥有最高风格定义权）。
- **先定画面主体，再谈动效**：立项时出 2 到 3 个方向的真实样张让创作者看图选，不让创作者在「简洁」「高级」这类形容词里选；分镜每镜声明画面里主要是什么（录屏、真实界面、生成图或视频、实拍、三维、代码图形、纯文字），要素材的镜头素材先到位，纯文字镜头时长默认不超过全片 30%，由 `validate_shots.py` 检查。
- **9 个零第三方依赖本地 Python 脚本**：把响度、真峰值、黑场/静帧/静音、音画字幕时间轴对齐、全片色带与运动包络（`rhythm-barcode.jpg`）、镜内动效轨迹条（`motion-strips/*.jpg`）、渲染前源码自检、状态快照与一键回滚从大模型口头自评里收回来。
- **跨题材通用**：项目自己的设定、声线、色板与错题留在各视频项目目录内，通用工作流本身零题材耦合。

## 仓库结构

```text
tiny-video-studio/
├── install.sh                       # 一键安装到 ~/.agents/skills/video-studio 及各 Agent 软链，并附环境与协同技能体检
├── skills/video-studio/
│   ├── SKILL.md                     # 主控入口与 8 条核心约束（v3.6）
│   ├── methods/
│   │   ├── shared-rules.md          # 引擎选型与通用做法依据
│   │   ├── timeline-ir-schema.md    # timeline.ir.json 与 timing.json 统一契约
│   │   ├── hooks-and-deai-baseline.md
│   │   ├── visual-and-motion-deai.md
│   │   ├── visual-style-catalog.md  # 可拓展风格与开源工具参考库（Reference Only）
│   │   └── project-archive-template.md
│   ├── modules/                     # 00–05 六位专项专家模块
│   ├── scripts/                     # 9 个零第三方依赖本地 Python 脚本
│   └── evals/trigger_cases.json     # 触发核对清单
└── examples/minimal-project/        # 最小可运行示例项目
```

## 快速安装

### 前置依赖与协同技能
- Python 3.10+（所有脚本仅用标准库；安装 `pillow` 可开启证据图时间码标注与 `rhythm-barcode.jpg`）
- FFmpeg / ffprobe（用于成片质检、响度测量与音效起音检测）
- 推荐公开协同技能（缺装易导致跳过部分质检或视觉退化成静态文字卡，执行 `./install.sh --check-only` 可一键检查并打印安装命令）：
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

全部脚本遵循统一退出码：`0` 通过、`1` 发现 FAIL（加 `--report-only` 恒返 `0`）、`2` 参数或输入有误。

| 分类 | 脚本 | 用途 |
|---|---|---|
| 校验门禁 | `script_deai_gate.py lint` | 检查口播/字幕双轨 AI 腔、句长与气口，读取 `--voice voice.md` 放行词与禁词 |
| 校验门禁 | `script_deai_gate.py diff` | 改稿保真对比，拦截改超比例、丢数字/专名、反转否定词或删出处 |
| 校验门禁 | `validate_shots.py` | 校验 `timeline.ir.json` 与 `timing.json` 帧连续性、时长对齐、字幕无标点与字级时间戳，每镜是否声明画面主体、登记的素材文件在不在、纯文字镜头时长是否超过 30%，并提醒单镜过长（>15s）与镜头密度过低，`--snapshot` 过闸自动存档 |
| 校验门禁 | `qa_gate.py` | 成片硬检（响度/真峰值/黑场/静帧/静音/像素格式/高静止伪动效拦截）并生成联系表、开场条、切点波形条、`rhythm-barcode.jpg` 与 `motion-strips/*.jpg` |
| 安全兜底 | `state_snapshot.py` | 对状态文件与源码执行 `save / list / rollback`；回滚前自动保护当前现场，不删快照外文件 |
| 提速工具 | `visual_deai_lint.py` | 渲染前静态扫描 `Math.random()`、无 `seed` 噪点、无参默认 `spring()`、直角白底文字卡、1%–4% 缓慢微缩放与常见 AI 模板套路，支持 `SPEC.md` `allow:` 放行 |
| 提速工具 | `script_deai_gate.py hook` | 硬检开场钩子字数、估算时长与禁词 |
| 提速工具 | `package_lint.py` | 多平台标题字数、折叠线截断与标题/封面去复读检查 |
| 提速工具 | `align_vo_subtitles.py` | 按 TTS 词句时间戳将配音与字幕精准对齐，生成字幕时间轴 |
| 提速工具 | `retention_align.py` | 将平台留存曲线 CSV 对齐 SRT 字幕，定位掉人台词 |
| 提速工具 | `sfx_attack.py` | 测量音效起音时间（峰值下 30 dB），换算准确落点时刻 |

## 30 秒体验示例项目

```bash
cd examples/minimal-project

# 1. 文案去 AI 味检查（读本地 voice.md 放行词）
python3 ../../skills/video-studio/scripts/script_deai_gate.py lint sample_script.md --track spoken --voice voice.md

# 2. 分镜 IR 四级预检并过闸留快照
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
