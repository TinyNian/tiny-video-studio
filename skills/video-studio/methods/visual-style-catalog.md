---
title: 可拓展视觉风格与开源渲染参考图谱（Reference Only）
type: style-catalog
version: 1.1
updated: 2026-12-10
---

# 可拓展视觉风格与开源渲染参考图谱

> **重要定位（必读）**：本文件只是一份**启发灵感、拓宽视野的参考素材库，绝不是固定倾向或封闭枚举**。
> 任何项目（无论是独创世界观的系列科普、产品发布片、品牌短片还是个人实验片）都完全可以在项目自己的 `SPEC.md` 中自由定义独立视觉风格、或跨流派自由混搭，绝不因为「不在下表中」就被限制或裁减。发现新的好风格或开源工作流，随时往本文追加即可。

---

## 一、10 种高辨识度参考风格速查（防滑回默认模板）

| 编号 | 参考流派 | 帧率与运动人格 | 核心材质与视觉密码 | 常见适配题材（非限制） | 参考开源栈 |
|---|---|---|---|---|---|
| 01 | 调查档案 / 纸媒剪报 / 地图拼贴 | 24fps；俯拍推拉 + 荧光笔涂抹 | 暖调新闻纸、撕边剪报、真实 GeoJSON 地图、胶带固定 | 深度调查、商业复盘、历史地缘 | MapLibre GL JS + Remotion / HyperFrames |
| 02 | 孔版印刷 Risograph / 丝网版画 | 12–15fps；硬切走纸、克制错位 | 2–3 专色分色、网点半调、刻意套印微偏 | 观点评论、文化观察、独立品牌 | `paper-design/shaders` + 专色 Canvas/WebGL |
| 03 | 沸腾线条手绘 / 拍二水彩炭笔 | 12fps 拍二；3 种子沸腾线仅作用于圈注 | 铅笔/炭笔肌理、水彩边缘渗色、纸张纤维 | 思辨随笔、心理学、反套路科普 | `p5.brush`（独立 WebGL2）+ `Rough.js` + `perfect-freehand` |
| 04 | 数学黑板 / 工程蓝图 / 示波器制图 | 60fps；公式连续拓扑变形、焦点隔离 | 暗板/蓝图细刻线、真实数学函数、旧节点降透留上下文 | 数学直觉、算法原理、物理电路 | `Manim` + `manim-voiceover` / `Typst` / `visx` |
| 05 | 复古 CRT / 模拟磁带 VHS / 终端像素 | 29.97fps 或真实敲击节拍 | 物理级色度串扰、扫描线、1-bit 抖动、真实终端输出 | 计算机史、开源与 CLI 教程 | `ntsc-rs` + `charmbracelet/vhs` |
| 06 | 等距机械剖面 / 程序化 3D 微缩 | 24–30fps；30° 正交等距、零件 Z 轴拆解 | 精密矢量机械剖面或哑光黏土质感、零件标号 | 硬件拆解、复杂系统运转原理 | `wheresryan22/anatomy` / `mcp-for-blender` / R3F |
| 07 | 混合媒介纪录片剪贴簿 | 24fps 档案馆影像 + 12fps 批注前景 | 公共档案馆影像底片 + 纸条贴片 + 红笔批注 + 总轨胶水层 | 人物传记、科学史、社会考据 | Archive.org/NASA 素材 + FFmpeg 胶水层 + Remotion |
| 08 | 瑞士国际主义动能排版 / 动态大字报 | 60fps；严格网格、快进慢停裁切 | 8 倍字号阶梯、85%+ 中性底配单一国际高亮色、发丝线 | 观点宣言、数据发布、高密度金句 | Remotion / HyperFrames + GSAP |
| 09 | 东方古籍版画 / 水墨宣纸 / 矿物图录 | 12–24fps；长卷平推、克制晕染 | 大面积留白、宣纸叠乘、水墨皴法与木刻细线、朱砂点睛 | 东方文化、民俗考据、古典题材 | `shan-shui-inf` + `p5.brush` + 宣纸叠乘 |
| 10 | 电影感产品录屏 / 空间追踪与鱼眼屏摄 | 60fps；阻尼推镜与光标聚焦 | 真实 UI 录屏、局部放大景深或桶形鱼眼摩尔纹标注 | 软件/AI 工作流实操、独立产品演示 | `openscreen` / `vibe-motion/fisheye-motion` |

---

## 二、可插拔开源视觉工作流候选（2026-12-09 GitHub 实测核验）

依托现有 `timing.json` + `timeline.ir.json` 的时间与叙事解耦，各项目可在不改动核心流程的前提下按需选用下列开源项目（下表明确区分**本机现状**与**按需候选**，未实测安装的不当作默认依赖）：

### 本机已具备或零安装可用
- **Remotion**（`remotion-dev/remotion`，现役主力）：配合已挂载的 5 个 `remotion-*` 技能，推荐按需补装官方 `@remotion/paths`、`@remotion/layout-utils`、`@remotion/noise`。
- **FFmpeg 8.1.2 + `ffmpeg-skill`**（本机已装）：可直接执行纯 RGB 物理胶水层（红橙 Halation + `rgbashift` + 动态颗粒 + 暗角）、12fps 拍二抽帧、`siti`/`signalstats` 视觉节律扫描。
- **GSAP**（`greensock/GSAP`，全插件免费，本机已挂 `gsap` 技能）：`SplitText`、`MorphSVG`、`Flip`、`DrawSVG` 均免费可用。
- **Blender + `workrally` CLI（`hunyuan-3d-v3.0`，本机已装）**：支持用单张高清参考图通过 CLI 直接生成最高 150 万面 PBR 网格并导入 Blender 补盲区、做部件高亮通道、形态键对比与一镜到底 3D 运镜。
- **本地动效/特效技能**（已安装）：`disney-animation-rule-skill`、`3d-chladni-render`、`fisheye-motion`、`printed-curtain-render`、`light-spotlight-render`、`remotion-code-motion-explainer`。

### 按需选用的高价值外部候选（实测核验，未预装）

| 项目 | 协议 | 解决什么视觉痛点 |
|---|---|---|
| [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes) | Apache-2.0 | 零 React 脚手架 HTML/GSAP/Canvas/WebGL 确定性转 MP4，适合快速试验纯前端异构风格 |
| [wheresryan22/anatomy](https://github.com/wheresryan22/anatomy) | MIT | 零依赖 Agent Skill，专攻复杂系统精密等距交互剖面图，替代简陋方块箭头 |
| [paper-design/shaders](https://github.com/paper-design/shaders) | Apache-2.0 | 30 种纸纹/网点/抖动/颗粒 WebGL 滤镜，源码支持 `speed={0}` + 外部 `frame` 做确定性渲染 |
| [rough-stuff/rough](https://github.com/rough-stuff/rough) + [perfect-freehand](https://github.com/steveruizok/perfect-freehand) | MIT | 固定 seed 手绘几何边 + 压感锥度笔触，纯函数帧确定 |
| [acamposuribe/p5.brush](https://github.com/acamposuribe/p5.brush) | MIT | 独立 WebGL2 版 `brush.js` 物理模拟铅笔、炭笔与水彩边缘渗色 |
| [airbnb/visx](https://github.com/airbnb/visx) + [phosphor-icons](https://github.com/phosphor-icons/core) | MIT | 真实数据图表与 6 档字重图标库，防止模型手搓假曲线与简陋 SVG |
| [DhaliwalX/fotufilm-engine](https://github.com/DhaliwalX/fotufilm-engine) + [spectral_film_lut](https://github.com/JanLohse/spectral_film_lut) | Apache-2.0 / MIT | Apple Silicon Metal 81 波长光谱胶片引擎（含 CLI/OFX）与可导 `.cube` LUT 管线 |
| [ntsc-rs/ntsc-rs](https://github.com/ntsc-rs/ntsc-rs) | Apache-2.0 核 | Rust 物理级 NTSC/VHS 信号模拟，提供 macOS 原生包与 OpenFX 插件 |
| [ManimCommunity/manim](https://github.com/ManimCommunity/manim) | MIT | 数学推导与公式连续拓扑变形，作单镜透明通道叠层 |
| [siddharthvaddem/openscreen](https://github.com/siddharthvaddem/openscreen) + [charmbracelet/vhs](https://github.com/charmbracelet/vhs) | MIT | 电影感产品录屏与 `.tape` 脚本确定性终端录像 |
| [Remocn/remocn](https://github.com/Remocn/remocn) | MIT | 900+ Remotion 组件与逐帧静态审片参考 |

### 实测排雷（选型注意）
- `OpenMontageInc/OpenMontage`：AGPL-3.0 强传染协议，仅参考公共档案馆素材检索思路，不拷源码进商业工程。
- `antiboredom/p5.riso`：Anti-Capitalist License 非标准商用协议，不直接商用。
- `theatre-js/theatre`（停更至 2024-08）与 `shikijs/shiki-magic-move`（2026-06 归档）：新项目不绑定。
- 网传 `FastBlend` / `ComfyUI-ColoristHalation` / `Deflicker` 仓库均已 404；原 `agx-emulsion` 已更名为 `andreavolpato/spektrafilm`。

---

## 三、如何扩展本参考库

当某个新项目跑出了一套高辨识度的原创风格（并经真片验证），可在项目收尾时经彻底去题材化抽象，按上方表格字段补充为新的一行参考条目，但始终保持「可选参考、项目自决」的定位。
