---
title: 可拓展视觉风格与开源渲染参考图谱（Reference Only）
type: style-catalog
version: 1.1
updated: 2026-12-15
---

# 视觉风格和渲染工具

按主体、叙事和交付环境选择参考。用真实素材试拍，优先沿用已有样张和项目约定。

---

## 一、风格参考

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

## 二、渲染工具

选型前确认安装情况、许可、输入输出格式和帧率。按项目时钟试合成，确认工具确实可用。

### 可选工具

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

### 使用前检查
核实所选项目的维护状态、许可证和商用条件。先用一段测试素材检查渲染与合成兼容性，再决定是否作为依赖。
