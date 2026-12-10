# tiny-video-studio

一套面向 Coding Agent（Claude Code / Codex / Antigravity 等）的**全流程视频创作工作流与确定性门禁脚本库（v3.3）**，覆盖立项建档、文案去 AI 味、配音混音、分镜动效、成片质检与多平台发包复盘。

核心设计哲学遵循 **State over Action**：确定性脚本只守住客观底线（校验门禁）与安全兜底（改前快照、一键回滚），其余视觉与动效实现空间完全交还给模型与创作者，不拿预定义动作列表锁死能力上限，也不对项目视觉风格设限。

## 核心特点

- **薄主控路由 + 6 位按需加载专家**：拆分为立项档案（00）、叙事与去 AI 味脚本（01）、配音与音效（03）、分镜与动效（02）、独立成片质检（04）、发布与复盘（05），按阶段加载 1 到 2 个模块，不塞爆上下文。
- **文本两阶段去 AI 味**：起稿阶段只守单线因果与红线，成稿后交独立上下文二审配合 `voice.md`（创作者口语档案优先级高于通用规则）与 `script_deai_gate.py`（支持双轨口播/字幕表格、5 轴防改反保真与数字/否定词防删改）。
- **视觉与动效去 AI 味**：提供 [visual-and-motion-deai.md](./skills/video-studio/methods/visual-and-motion-deai.md) 工程基线（拆轨阻尼配方、混合帧率、表面肌理与纯 RGB 物理胶水层、Pass 1 前置 3 静态锚点帧 + 短样片止损），并附可拓展的 [visual-style-catalog.md](./skills/video-studio/methods/visual-style-catalog.md)（仅作启发参考，项目 `SPEC.md` 永远拥有最高风格定义权）。
- **9 个零第三方依赖本地 Python 脚本**：把响度、真峰值、黑场/静帧/静音、音画字幕时间轴对齐、全片色带与运动包络（`rhythm-barcode.jpg`）、镜内动效轨迹条（`motion-strips/*.jpg`）、渲染前源码自检、状态快照与一键回滚从大模型口头自评里收回来。
- **跨题材通用**：项目自己的设定、声线、色板与错题留在各视频项目目录内，通用工作流本身零题材耦合。

## 仓库结构

```text
tiny-video-studio/
├── install.sh                       # 一键安装到 ~/.agents/skills/video-studio 及各 Agent 软链
├── skills/video-studio/
│   ├── SKILL.md                     # 主控入口与 8 条铁律（v3.3）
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

### 前置依赖
- Python 3.10+（所有脚本仅用标准库；安装 `pillow` 可开启证据图时间码标注与 `rhythm-barcode.jpg`）
- FFmpeg / ffprobe（用于成片质检、响度测量与音效起音检测）
- 可选协同技能：[kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill)、[remotion-dev/skills](https://github.com/remotion-dev/skills)

### 一键挂载到本机 Agent

```bash
git clone https://github.com/TinyNian/tiny-video-studio.git
cd tiny-video-studio
./install.sh
```

默认将 `skills/video-studio` 软链到 `~/.agents/skills/video-studio`，并同步挂载到本机已存在的 Claude Code（`~/.claude/skills/`）、Codex（`~/.codex/skills/`）与 Antigravity（`~/.gemini/antigravity/skills/`）技能目录。传 `--copy` 可改为完整复制安装。

## 本地脚本一览

全部脚本遵循统一退出码：`0` 通过、`1` 发现 FAIL（加 `--report-only` 恒返 `0`）、`2` 参数或输入有误。

| 分类 | 脚本 | 用途 |
|---|---|---|
| 校验门禁 | `script_deai_gate.py lint` | 检查口播/字幕双轨 AI 腔、句长与气口，读取 `--voice voice.md` 放行词与禁词 |
| 校验门禁 | `script_deai_gate.py diff` | 改稿保真对比，拦截改超比例、丢数字/专名、反转否定词或删出处 |
| 校验门禁 | `validate_shots.py` | 校验 `timeline.ir.json` 与 `timing.json` 帧连续性、总时长与氛围密度，`--snapshot` 过闸自动存档 |
| 校验门禁 | `qa_gate.py` | 成片硬检（响度/真峰值/黑场/静帧/静音/像素格式）并生成联系表、开场条、切点波形条、`rhythm-barcode.jpg` 与 `motion-strips/*.jpg` |
| 安全兜底 | `state_snapshot.py` | 对状态文件与源码执行 `save / list / rollback`；回滚前自动保护当前现场，不删快照外文件 |
| 提速工具 | `visual_deai_lint.py` | 渲染前静态扫描 `Math.random()`、无 `seed` 噪点、无参默认 `spring()` 与常见 AI 模板套路，支持 `SPEC.md` `allow:` 放行 |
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
