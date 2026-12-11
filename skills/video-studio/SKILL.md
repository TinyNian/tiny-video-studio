---
name: video-studio
description: >-
  做口播、科普和系列长视频，覆盖从文案、配音、分镜到质检、发布和复盘的全流程。开新视频系列、写口播稿去 AI 味、配音混音、做分镜出片、成片审片、打发布包或复盘数据时使用；15 到 30 秒的品牌或产品发布片走 brand-launch-video-star，纯剪辑转码走 ffmpeg-skill。
---

# 视频创作技能（v3.6）

本技能把一期视频拆成立项、文案、配音、分镜、质检、发布复盘几步，每步对应一个模块。默认引擎是 Remotion（各项目也可按需选用或插拔其他渲染工具）。开工时先读目标项目自己的档案、口语声纹和视觉规范，再按当前步骤只读命中的 1 到 2 个模块，不要一次读完全部模块。

## 一、开局先读项目档案

1. 首次开新片或大改前，读一遍 [shared-rules.md](./methods/shared-rules.md)，里面是引擎选型和各项做法的出处。做视觉与动效阶段按需读 [visual-and-motion-deai.md](./methods/visual-and-motion-deai.md)；需要拓宽风格思路时可翻 [visual-style-catalog.md](./methods/visual-style-catalog.md)（仅作可选参考，不构成固定倾向，项目自己的 `SPEC.md` 永远拥有最高风格定义权）。
2. 看目标项目（系列）根目录。有 `系列创作档案.md`，或者 `项目创作档案.md`、`voice.md`、`SPEC.md`、`错题与经验集.md` 里任意一份，就算已有项目：先读现有档案和错题集，避开历史上踩过的坑，缺的文件等用到那一步再补，不重新立项。接老项目的做法见 [00-series-producer](./modules/00-series-producer/SKILL.md)。
3. 这五份文件一份都没有，才立项：读 00 模块，按 [project-archive-template.md](./methods/project-archive-template.md) 建档。视觉方向还没定时，按 00 模块「视觉方向怎么和创作者对齐」做：出几个方向的样张让创作者看图选，不让创作者在形容词里选。

## 二、路由表

按一期视频实际的先后顺序排。分镜要用配音产出的 `timing.json`，所以配音在分镜之前。

| 步骤 | 什么时候用 | 读取模块 |
|------|------------|----------|
| 立项 | 要开一个新系列，或老项目缺档案、`voice.md`、`SPEC.md`，或每期开工前要一份简报。 | [00-series-producer](./modules/00-series-producer/SKILL.md) |
| 文案 | 要写或改口播稿，想开场钩子，或觉得稿子太像 AI 写的。 | [01-narrative-script](./modules/01-narrative-script/SKILL.md) |
| 配音 | 稿子定了，要合成配音、配背景音乐和音效、把响度调到目标值。 | [03-audio-sound-engineer](./modules/03-audio-sound-engineer/SKILL.md) |
| 分镜 | 配音出了 `timing.json`，要排分镜、写 `timeline.ir.json` 并做出画面。 | [02-storyboard-director](./modules/02-storyboard-director/SKILL.md) |
| 质检 | 成片出来了，发布前要查一遍。 | [04-visual-qa-inspector](./modules/04-visual-qa-inspector/SKILL.md) |
| 发布复盘 | 要打平台发布包、写置顶评论和回复，或者拿到数据要分析观众为什么划走。 | [05-release-analytics](./modules/05-release-analytics/SKILL.md) |

## 三、本地脚本

脚本在 `~/.agents/skills/video-studio/scripts/`，命令统一写成 `python3 ~/.agents/skills/video-studio/scripts/<脚本名>.py …`，在视频项目目录下执行。检查类脚本发现 FAIL 默认返回 1，加 `--report-only` 时恒返回 0，参数或输入文件有误返回 2。

| 分类 | 脚本 | 做什么 |
|------|------|--------|
| 校验（不过就不能往下走） | `script_deai_gate.py lint` | 检查口播稿的 AI 腔、句长和气口；`--voice voice.md` 读个人放行词和禁词，`--track spoken\|shown` 选口播轨或字幕轨。 |
| 校验 | `script_deai_gate.py diff` | 对比改稿前后，改坏或改反了就报失败。 |
| 校验 | `validate_shots.py` | 检查 `timeline.ir.json` 和 `timing.json` 能不能进渲染：覆盖帧连续性、时长对齐、字幕无标点、单行字数上限、字级时间戳来源，每镜是否声明了画面主体、登记的素材文件在不在、纯文字镜头时长有没有超过 30%，并提醒单镜过长（>15s）和镜头密度过低；`--snapshot` 在校验通过时存一份存档。 |
| 校验 | `qa_gate.py` | 对成片做定量检查并出审片用图，指标不过（含高静止伪动效 `calm_ratio ≥ 0.90` 且 `motion_l1_avg < 0.80`）就报失败。 |
| 通用工具 | `align_vo_subtitles.py` | 读取 TTS 字级时间戳与精确裁静音偏移，自动产出无标点语义短句字幕、`timing.json`、`.srt` 与关键词帧号 `cues`，严禁按字数估算字幕时间。 |
| 兜底 | `state_snapshot.py` | `save --project . --label <标签>` 存快照，`list` 查看，`rollback --project . --snap <标签或快照 ID>` 回滚；`latest` 只指最近一个手动快照。要进快照的源码写在项目的 `.video-studio/snapshot-files.txt`。 |
| 提速工具（只出报告，不当门禁） | `script_deai_gate.py hook` | 硬检开场钩子候选的字数、估算时长和禁词，只出通过与否，不打分。 |
| 提速工具 | `visual_deai_lint.py` | 渲染前扫描源码中的确定性坑（`Math.random()`、无 seed 噪点、Remotion CSS `transition`）与高频 AI 视觉/动效套路；默认只出报告返回 0，读 `--spec SPEC.md` 的 `allow:` 放行项，不限制独立风格。 |
| 提速工具 | `package_lint.py` | 检查发布标题的字数和折叠线截断，标题和封面文字有没有复读。 |
| 提速工具 | `retention_align.py` | 把留存曲线和字幕对齐，找出掉人的位置。 |
| 提速工具 | `sfx_attack.py` | 量音效的起音时间，用来把音效落点对准画面。 |

混音和响度没有专用脚本，用 `ffmpeg-skill` 的 `audio.py` 和 `loudness.py`。提速工具遇到覆盖不了的情况（新滤镜、异形字幕、定制动效），可以读项目档案和 `SPEC.md` 后直接写临时代码，成品过校验脚本即可。

## 四、必须遵守的 8 条（只在这里写一遍）

1. 校验脚本不过不往下走。`script_deai_gate.py lint`、`script_deai_gate.py diff`、`validate_shots.py`、`qa_gate.py` 报 FAIL 就先修到过，不绕过、不豁免。`--report-only` 只用来看报告，不算通过。
2. 改关键文件前先手动 `save` 快照。改分镜、`timeline.ir.json`、`SPEC.md` 或画面源码之前，先跑 `state_snapshot.py save --project . --label <标签>`。`validate_shots.py --snapshot` 存的是校验通过时的存档，不能代替改前的手动快照。
3. 修补最多 2 轮。文案修补最多 2 轮，成片质检里同一个红项也一样；2 轮还不过就停下来问创作者，并把原因记进错题集。
4. 上下文隔离。文案二审和成片终审优先交给干净上下文的子代理，不要把制作过程里的辩解喂给它；当前环境没有授权子代理时，在同一会话完成，并在结论第一行写“未隔离审阅”。
5. 叙事、画面与字幕。一期只答一个核心问题，按因果一环扣一环讲，不并列报特征名；增删内容或改画风时回到全片分镜重新排信息疏密，不局部打补丁；每镜在 `timeline.ir.json` 里如实声明画面主体（`subject.kind`），纯文字镜头的时长默认不超过全片 30%，用到录屏、生成图、生成视频、实拍或三维的镜头先把素材做出来再渲染；不用左右双栏圆角展板、直角纯白边框文字卡或简陋符号敷衍机制，也不靠 2%–3% 缓慢缩放加进度条应付静帧检测；禁止图文张冠李戴，禁止单张静态图反复撑多个核心机理镜；新风格或大重构未先过 Pass 1（3 张静态锚点帧 + 10–15 秒短样片）前不渲染全片；动效触发必须绑定到口播关键词真实帧号（Cue 驱动），优先做高模型复用率的一镜到底空间运镜与局部精准高亮。展示字幕必须无标点符号、按语义与语音气口断行、单行不超过 16 个视觉字，且时间轴必须来自 TTS 字级时间戳（禁止按字数估算）。
6. 声音。旁白、BGM、音效三轨齐备，响度目标 -18 LUFS，容差 ±1.0，真峰值高于 -1.0 dBTP 或量不到峰值都算失败。不交纯干声，也不交被旁白盖住的假 BGM。
7. 数字和出处不编造。人名、年份、数据、文献号和评论回复，写之前对照一手原稿，没核实的写“未核实”；类比和数据来源要合乎常理，不能削弱主体。
8. 复盘先排混淆项。归因数据之前，先剥离付费投流、发布时段、平台算法池和片长差异。

这些规则里来自第 08 期的部分，出处见 [shared-rules.md](./methods/shared-rules.md) 第二节。

## 五、协同的外部技能

执行仓库根目录的 `./install.sh --check-only` 可一键检查下方基础依赖与协同技能是否就位，并输出缺失项的安装命令：

- 剪辑转码、字幕、混音和响度：`~/.agents/skills/ffmpeg-skill`（`check.py`、`audio.py`、`loudness.py`、`cut.py`，开源仓库 `kajisho5/ffmpeg-skill`）。
- Remotion：`remotion-best-practices`、`remotion-markup`、`remotion-captions`、`remotion-render`、`remotion-multimedia`（开源仓库 `remotion-dev/skills`）。
- 动效、粒子和音效：`disney-animation-rule-skill`、`3d-chladni-render`、`pixel2motion`（开源仓库 `vibe-motion/skills`），`remotion-code-motion-explainer`（`vibe-motion/remotion-code-motion-explainer`），`sound`（`vibe-motion/sound`，Freesound CC0 真实音效，禁止用代码正弦波敷衍）。
- 3D 资产与多模态生成（按需，需凭据）：`workrally`（全局 `~/.agents/skills/workrally`；支持真实参考图生成 `hunyuan-3d-v3.0` `.glb` 模型并导入 Blender 精修）与豆包 `arkcli`（带字级时间戳的 TTS 配音；`arkcli +gen --modality image|video` 也能生成图片和视频素材）。
- 触发核对清单：[evals/trigger_cases.json](./evals/trigger_cases.json) 是人工核对清单，没有自动执行器。改过本文件的 description 或路由表后，把里面的话逐条问一遍，看有没有进到对的模块，负例有没有误触。
