---
name: video-studio-visual-qa-inspector
description: 视频创作的成片质检模块。成片出来后先跑 qa_gate.py 做数值检查并出证据图，再交给干净上下文的审片人按清单看图，给出 APPROVE、FIX 或 UNVERIFIABLE，缺陷按根因退回对应模块。
---

# 成片质检

## 职责边界

- 管什么：成片发布前的验收，包括数值检查、证据图、按清单看图裁决，以及把缺陷退回对应模块。
- 不管什么：不替制作者改片；没看到证据图的成片不给 APPROVE。
- 代码跑通、MP4 导出成功不等于成片合格。终审交给干净上下文的子代理，隔离规则和没有授权子代理时的写法见入口 [SKILL.md](../../SKILL.md)「必须遵守的 8 条」第 4 条。

## 一、先跑 qa_gate.py

在视频项目目录下执行：

```bash
python3 ~/.agents/skills/video-studio/scripts/qa_gate.py final.mp4 \
  --out-dir ./qa_out \
  --ir timeline.ir.json
```

- 返回 0 通过，1 有 FAIL，2 参数或输入文件有误。`--report-only` 只出报告，有 FAIL 也返回 0，不算通过。
- 没有 `timeline.ir.json` 时，用 `--cuts 3.5,12.2` 手动给切点秒数。
- 竖屏成片加 `--platform douyin|xiaohongshu|shorts|bilibili`，选安全区红框对应的平台。
- 目标响度默认 -18.0 LUFS，容差 ±1.0，可用 `--target-lufs`、`--lufs-tol` 改。
- `qa_out/` 是每次跑出来的产物，加进项目的 `.gitignore`。

### 脚本判 FAIL 的项

1. 没有视频流，或没有音频流。
2. 视频流和音频流的时长相差超过 0.15 秒。
3. 综合响度不在目标 ±容差内；真峰值高于 -1.0 dBTP，或者量不到真峰值。
4. 像素格式不是 `yuv420p`（`yuvj420p` 只记警告）。传了 `--ir` 时，帧率或分辨率和 IR 里的 `fps`、`resolution` 不一致。
5. 内建扫描，在片中任何位置：黑场达到 1.0 秒，画面静止达到 3.0 秒，静音超过 2.0 秒。报告里列出每一处的起止时间。短于 1.0 秒的黑段只记警告。这三个阈值是经验值，只用第 08 期成片校过：该片最长黑段 0.33 秒，最长单段静帧 2.47 秒，没有静音段。
6. 找到 ffmpeg-skill 时，再取它的 `check.py --content --json` 里的 `black`、`frozen`、`silence`、`dropouts`、`flashes`、`first frame` 六行，任何一行不是 PASS 就判 FAIL。内建扫描和 `check.py` 两路结果取并集。
7. 联系表或开场条没生成。这两张图是审片人必看的，缺一张就没法审，所以记一条 FAIL，原因见报告的 `evidence.errors`。切点条、手机端拼图、闪帧条出图失败只记警告。
8. 高静止伪动效（防 PPT 混过关）。片长达到 15 秒且 `rhythm-barcode.jpg` 计算出的 `calm_ratio ≥ 0.90` 且 `motion_l1_avg < 0.80` 时判 FAIL（典型特征是靠 2%–3% 微缩放配进度条绕过静帧检测，全片九成以上时间几乎不动）；`0.85 ≤ calm_ratio < 0.90` 时记警告。确属刻意极简静画风格的片子可传 `--allow-high-calm` 降为警告。

ffmpeg-skill 依次在环境变量 `FFMPEG_SKILL_DIR`、`~/.agents/skills/ffmpeg-skill` 里找，报告记下所用的版本和 git 提交号。没找到时只有内建扫描，报告会写明上游的闪帧、数字爆断、首帧纯色这三项没有检查。`check.py` 的输出解析不出来时，报告的警告里写原因，不会悄悄当作通过。

### 只记警告的项：亮度突变

内建扫描把画面缩到 160 宽，逐帧取亮度均值（0 到 255）。某一帧比前一帧跳变 40 以上，并且 3 帧之内回到跳变前那一帧的 ±15 以内，记为一处亮度突变，报告里带帧号、秒数和亮度。这三个数是经验值，没有出处。它只记警告，不判 FAIL：第 08 期成片在 149.97 到 158.67 秒有几段 0.10 到 0.33 秒的有意暗闪，判 FAIL 会让它过不了自己的检查。上游 `check.py` 的 `flashes` 只认“单独一帧和前后两帧都不同”，实测连续 2 帧的纯白闪它报 0 处，所以内建这一遍不能省。

### 产物

`qa_report.json` 先写，里面是全部数值和失败项，这时 `status` 是 `INCOMPLETE`（数值已有失败项则是 `FAIL`）；图出完才改成 `PASS` 或 `FAIL`。出图中途被杀掉，磁盘上的报告也不会是 `PASS`，已经量好的数值不会丢。

- `contact-sheet.jpg`：联系表，约每 10 秒一帧，最少 12 帧，最多 48 帧，带时间码。最后一帧取视频流末尾前 2 帧。
- `opening-strip.jpg`：开场 0 到 1 秒的 6 帧（0、0.2、0.4、0.6、0.8、1.0 秒）。
- `cut-strips/*.jpg`：每个切点一张。上排是切点前 3 帧和后 3 帧的连续帧，标了帧号，切点帧标 `CUT`；下排是同一时间窗的音频波形，红线对着切点。切点全部出图，超过 24 个时均匀抽 24 个，跳过的写在报告的 `evidence.cut_strips.skipped`。
- `flash-strips/*.jpg`：每处亮度突变一张，做法同切点条（闪帧起始帧的前 3 帧和后 3 帧，标 `FLASH`，下排是音频波形）。最多 8 张，超过时取亮度跳变最大的 8 处，其余写在报告的 `evidence.flash_strips.skipped`。没有亮度突变时没有这个目录。
- `rhythm-barcode.jpg`：全片三轨总览图（上轨 Movie Barcode 色带查色彩漂移/串色，中轨帧间 L1 运动包络曲线查“前冲后死”或节奏呆板，下轨时间刻度、切点与 IR 密度层）。出图失败只记警告，不判 FAIL。
- `motion-strips/*.jpg`：抽样镜头的镜内每 0.25 秒等间隔 6 帧动效轨迹条（最多 6 段），供审片人肉眼看单镜进出场错峰、阻尼过冲与阅读停顿。出图失败只记警告，不判 FAIL。
- 竖屏成片出 `mobile-safe-360px-<platform>.jpg`：360px 宽的 4 帧，叠平台界面遮挡红框。红框比例是经验值，未对照平台文档。横屏成片出 `mobile-360px.jpg`，同样 4 帧，不画红框。

## 二、看图裁决

交给审片人的材料：成片路径、`qa_report.json`、上面的证据图、脚本定稿、`timeline.ir.json`、`SPEC.md` 与项目 `anchors/` 风格基准帧（如有）。不给制作过程里的辩解。

审片人听不到声音，响度、真峰值、静音和爆断由 `qa_report.json` 的数值承担，审片人不对听感下结论。执行顺序：**先写 3–5 句纯客观画面描述（不下好坏评语），再逐项核对下方必查清单，最后输出三态裁决**。

### 必查清单，每项注明看哪张图

1. 开场。看 `opening-strip.jpg`：0 到 1 秒内主体是否在动，陌生人能不能一眼看出主图形。
2. 画面主体兑现。看联系表，对照 `timeline.ir.json` 每镜的 `subject.kind`：声明为录屏、生成图、生成视频、实拍或三维的镜头，画面里是不是真有这样东西；标成 `code_graphic` 的镜头，是真有图形，还是只有文字加细线、进度条和数字。全片翻下来如果每一帧都只有文字，直接判 FIX，根因归 `shot_layout_or_render`。
3. 风格与反模板。看联系表与 `anchors/`（如有）：是否忠实执行 `SPEC.md` 锁定的独立风格；有没有退化成未放行的圆角塑料框、直角纯白边框文字卡、双栏展板、左侧装饰色条、紫蓝霓虹发光或简陋占位图。
4. 表面肌理与色彩一致。看 `rhythm-barcode.jpg` 与联系表：全片色彩有无莫名漂移、串色或偏色；画面是否存在大片塑料死平滑（非项目刻意极简白底）或材质割裂。
5. 单镜动效与节奏。看 `motion-strips/*.jpg` 与 `rhythm-barcode.jpg` 中轨：单镜是否存在全员齐刷刷淡入上滑、明显橡皮筋过冲、阅读期无动机漂浮，或“前冲后死”式呆板节律。
6. 信息疏密。看联系表与 `rhythm-barcode.jpg` 下轨：各段是否符合 `atmosphere / mechanism / climax` 的分层，哪一段过密或过空。
7. 钩子兑现。对照脚本定稿里开场承诺的问题和联系表，正片里有没有交代。
8. 手机端。看 `mobile-*.jpg`：字号在 360px 宽下是否清晰；竖屏成片再看字幕和核心图形有没有压进红框。
9. 切点和闪帧。看 `cut-strips`：切点前后 3 帧有没有闪帧、重影、运动方向突然反转；波形在切点处有没有尖峰或断口。看 `flash-strips`：报告里每处亮度突变，是有意的效果还是残帧。
10. 落版。看联系表最后一帧：片尾的数值、名称、资料页是否完整，没有被截断。抽样以外的帧看不到。

### 三态裁决

- 只写 `APPROVE`、`FIX`、`UNVERIFIABLE`，不打主观分。看不到真实的证据图时一律写 `UNVERIFIABLE`，不凭代码或日志给 `APPROVE`。
- 缺陷每条一行，最多列 3 到 5 条必改项：`[P0/P1/P2] t=14.2s · 位置 · 问题 → 改法 · 保留项`。

## 三、FIX 之后按根因退回

每条缺陷只归一个根因，退给对应模块，不在原提示词或原代码末尾叠补丁：

1. `script_or_fact_error`：退回 [01-narrative-script](../01-narrative-script/SKILL.md)。改之前先列出要保留的事实，改完重跑 `script_deai_gate.py diff`。
2. `shot_layout_or_render`：构图、信息疏密或渲染代码的问题，退回 [02-storyboard-director](../02-storyboard-director/SKILL.md)，整段重写这一镜或重排疏密，清掉旧的矛盾规则。
3. `audio_sync_or_level`：退回 [03-audio-sound-engineer](../03-audio-sound-engineer/SKILL.md)，重调停顿、音效落点或背景音乐压低参数。

同一个红项修 2 轮还没过，按入口「必须遵守的 8 条」第 3 条停下来问创作者，并让 [00-series-producer](../00-series-producer/SKILL.md) 把原因记进项目的 `错题与经验集.md`。
