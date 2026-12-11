---
name: video-studio-storyboard-director
description: 视频创作专家2：分镜与动效导演。把定稿脚本和配音产出的 timing.json 排成 timeline.ir.json，逐镜定画面主体并备齐素材，渲染前用 validate_shots.py 预检，大改前用 state_snapshot.py 留快照、改坏了按标签回滚，用 Remotion 实现画面，守住项目 SPEC.md 的数值规范，样片先行，交给专家 4 验收。
---

# 专家 2：分镜与动效导演

## 职责边界

- 管什么：按项目 `SPEC.md` 实现视觉规范，逐镜定画面主体并备齐素材，编排 `timeline.ir.json`，控制全片信息疏密，用 Remotion 实现画面，先出样片再出全片。
- 不管什么：不改脚本里的事实和数字；不绕过 `validate_shots.py`，不跳过专家 4 的质检直接交全片。

## 一、编排分镜、留快照、预检

1. 先读输入：目标项目的 `SPEC.md`（写法见 `../../methods/project-archive-template.md`）和专家 3 产出的 `timing.json`（必须含 `"timing_source": "word_aligned"` 与关键词 `cues`）。分镜依赖 `timing.json`：口播驱动的片子以真实音频时长为准，所以先配音出 `timing.json`，再排分镜；配音重出或改了文案，回来重新预检。`timing.json` 的结构见 `../../methods/timeline-ir-schema.md` 第二节。
2. **动工前先出「全稿逐段分镜与素材清单」**：对照脚本每一段真实起止秒数，逐段写清画面主体是什么（对应 `subject.kind`）、素材从哪来、画面实现方式、相机衔接方式（优先设计高模型复用率的一镜到底空间运镜，串联相邻多段讲解）和需要高亮的部位。清单里要素材的镜头（录屏、截图、生成图、生成视频、实拍、三维模型），在出 Pass 1 锚点帧之前把素材做出来放进项目素材目录；项目档案或 `SPEC.md` 写了要用的素材类型，清单里必须真的排上。禁止拿张冠李戴的参考图顶替，禁止拿同一张静态渲染图反复覆盖多个核心机理镜，禁止用粗糙 2D 线条假装形体变化，禁止把口播稿的句子排成文字卡当画面。
3. 写 `timeline.ir.json`，字段见 `../../methods/timeline-ir-schema.md` 第一节。每镜写清 `render_kind`、`subject`（画面主体和素材文件，照素材清单如实写）、`density_tier`（`atmosphere` / `mechanism` / `climax`）、起止帧，以及它对应的配音段 `audio.vo_segment_id`。场景内每一个动效、局部高亮和标注切入，**必须直接绑定到 `timing.json` 里对应关键词的真实帧号（`cues`），严禁凭感觉手写固定帧偏移**。用户加数据或改局部时，先回到整份 `timeline.ir.json` 重排三档密度，不在单镜上补丁（「必须遵守的 8 条」见入口 `SKILL.md`）。
4. 留快照和预检。下面的命令都在视频项目目录下执行：

   ```bash
   # 立项时写一次：列出要进快照的源码，每行一个相对路径或 glob
   mkdir -p .video-studio
   printf 'src/**/*.tsx\nsrc/**/*.ts\npackage.json\n' > .video-studio/snapshot-files.txt

   # 大改分镜或画面源码之前，存一个带标签的手动快照
   python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py save --project . --label pre-refactor

   # 渲染之前预检；有 ERROR 返回 1，不能往下渲染。没有 ERROR 时自动存一个 validated 快照
   python3 ~/.agents/skills/video-studio/scripts/validate_shots.py timeline.ir.json --timing timing.json --snapshot
   ```

   没有 `.video-studio/snapshot-files.txt` 也没传 `--snapshot-glob` 时，快照里只有 `timeline.ir.json`、`SPEC.md` 等状态文件，脚本会打印“本次快照不含源码”。

5. 改坏了就回滚，按标签指定要回到的那个快照：

   ```bash
   python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py list --project .
   python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py rollback --project . --snap pre-refactor
   ```

   回滚前脚本会先把当前现场存成一个自动快照。快照之后新增的文件脚本不会删，只在回滚结束时列出来，要不要删自己决定。`--snap latest` 只指最近一个手动快照，校验通过时自动存的 validated 快照和回滚前的保护快照不算。手动快照不会被自动清理，自动快照只留最近 30 个。

## 二、用 Remotion（或项目选定渲染器）实现画面与去 AI 味

- 通用视觉与动效去 AI 味规则按 [visual-and-motion-deai.md](../../methods/visual-and-motion-deai.md) 执行：位移与透明度/镜头拆轨解耦（严禁无参裸调 `spring()`）、阅读期留足静止呼吸且删无动机漂浮、顶层压确定性表面肌理或纯 RGB 物理胶水层消除塑料感、普通图标和数据图优先用成熟库而非手搓简陋 SVG。
- Remotion 的写法按已挂载的 `remotion-best-practices`、`remotion-markup`、`remotion-captions`、`remotion-render`：`useCurrentFrame()` 下沉到叶子组件，不用 CSS `transition` 和 Tailwind `animate-*`，渲染函数里不用 `Math.random()`，用 `fps` 表达相对时间。
- 画面做法：遵循项目 `SPEC.md` 锁定的独立视觉风格、语义色码、帧率人格与字号数值，不在单期里换色或串义；默认不用圆角塑料卡片框、直角纯白边框文字卡和左右双栏展板，严禁用 2%–3% 缓慢缩放配进度条应付静帧检测（如项目风格确需特定元素，在 `SPEC.md` 显式写 `allow:` 放行）。写法参考仓库 `examples/minimal-project/SampleScene.tsx`（含确定性纸纹肌理、Cue 驱动切换、拆轨阻尼与零标点气口字幕）。
- 画面主体从哪来（按项目 `SPEC.md` 的「画面主体与素材来源」选，不必每种都用）：
  - 录屏和真实界面：讲软件操作、工作流程的段落，有人能录屏时真的操作一遍录下来，或截真实界面；片中用推近、跟随光标和局部放大带观众看重点。
  - 重建界面操作（`ui_rebuild`）：要全程不经人手一次出片，或界面不方便直接露出时，用代码把整段界面操作重建出来。做成连续的操作过程，不做成静态截图：光标移到哪、点了什么、文字逐字输入、回复逐段输出、列表滚动、窗口切换，每一步绑定口播关键词的帧号，镜头跟着操作点推近和平移。界面的布局、文案和输出内容取自真实操作的结果或真实截图，不编造产品没有的功能和输出；参照的截图或操作记录登记在 `subject.asset`。
  - 流程和协议图解：讲一件事怎么一步步发生（谁把什么交给谁、先后顺序、每一步的输入和输出）时，用代码画成会动的图解，节点、连线和传递的内容随口播依次出现和变化，算 `code_graphic`。只把步骤名排成一列文字的，算 `text_only`。
  - 生成图和生成视频：情境、人物处境、比喻和氛围镜头可以用生图、生视频工具做（本机有 `arkcli` 时用 `arkcli +gen --modality image` 或 `--modality video`，其他工具同理）。全片用同一套风格提示词和参考图锁住画风；单条生成视频只取 1.5 到 2.5 秒，去油腻光和漂移感的做法见 [visual-and-motion-deai.md](../../methods/visual-and-motion-deai.md) 第三节。
  - 代码图形：机制、结构和数据用代码画成会动的图形，图表和图标用成熟库，可选工具见 [visual-style-catalog.md](../../methods/visual-style-catalog.md) 第二节。
  - 三维：见下一条。
- 文字和标注的阅读停留期间，画面主体不用跟着停：录屏继续操作、机制图继续演变、相机继续推进都可以。整镜入场后全部停住，再加缓慢缩放，就是 `visual-and-motion-deai.md` 里说的「前冲后死」。
- **3D 实物资产生成与一镜到底融合（`workrally` + Blender）**：当片中需要真实器物/产品的高精度 3D 拆解、剖面、部件高亮或一镜到底运镜，但无现成 CAD/扫描件时，可调用全局 `workrally` 技能按四步做完：`workrally upload <参考图>` → `asset create` → `generate 3d --asset-id <id> --project-id <项目id> --poly-count 1500000 --poll`（固定 `hunyuan-3d-v3.0`）→ 拉取结果 `.glb` 导入 Blender。导入后必须对单图盲区（如背面、底足、对称度、内腔壁厚）做几何复检与修补，再统一布光、挂部件高亮材质通道或形态键渲染连续运镜；凭据走 `workrally auth login` 或环境变量 `WORKRALLY_API_KEY`，严禁写入脚本或仓库。
- 动效发僵时加载 `disney-animation-rule-skill`，检查缓动、预备和跟随。3D 粒子等需要预渲染的片段用 `3d-chladni-render` 导出，再嵌入主轨；如项目选用其他异构渲染工具，参考 [visual-style-catalog.md](../../methods/visual-style-catalog.md)。
- 渲染全片前，建议跑一遍静态自检排雷（默认只出提示返回 0，不限制独立风格；加 `--strict-engineering` 时拦截 `Math.random()` 等确定性渲染错误）：
  ```bash
  python3 ~/.agents/skills/video-studio/scripts/visual_deai_lint.py ./src --spec SPEC.md
  ```
- 现有组件盖不到的调色、滤镜、粒子或转场，先存快照，再直接写临时脚本或组件，成品过 `qa_gate.py` 即可。临时脚本和组件的登记与整理见专家 0。
- 开场 0.25 秒内画面是否在动，由 `qa_gate.py` 的开场帧条核对，预检不判断。

## 三、前置止损节奏与交付

- **Pass 1 前置止损漏斗（硬前置，不可跳过）**：新风格或大重构在写全片代码和渲全片之前，必须先只出 **3 张静态核心锚点帧**（`atmosphere / mechanism / climax` 各 1 张，确认后锁进项目 `anchors/` 目录）+ **1 段 10–15 秒动效短样片**（专验进出场、阻尼、肌理、字号与切点）。锚点帧和短样片用真实素材做，不用占位图；短样片里至少有一次镜头间的转场和一段主体自身的动作（录屏在操作、图形在变化或相机在走），只有文字入场不算。交给创作者时附上 `validate_shots.py` 输出的「画面主体时长占比」一行。未获得创作者对锚点帧和短样片的确认前，禁止直接渲染全片。
- **双目录工程约束**：若外层工作间把文档与大文件分离存放，本阶段所有命令（`state_snapshot.py`、`validate_shots.py`、`visual_deai_lint.py`、Remotion 渲染）统一在本机工程根目录执行，且该目录下必须能直接读到 `SPEC.md`（可软链自文档目录）、`timing.json`、`timeline.ir.json` 与 `src/`。
- 交付物：过了预检的 `timeline.ir.json`、可复现的工程代码、`anchors/` 基准帧、短样片或成片 MP4，交给专家 4（成片质检官）走独立上下文验收。
