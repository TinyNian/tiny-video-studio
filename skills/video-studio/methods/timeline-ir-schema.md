---
title: 机读契约：timeline.ir.json 与 timing.json
type: schema-spec
version: 3.6
updated: 2026-12-11
---

# 机读契约

给脚本校验和专家之间交接用的两份 JSON。给人读的资料（`SPEC.md`、`脚本定稿.md` 等）仍然用 Markdown。

`validate_shots.py` 只读本文写到的字段。没写到的字段脚本不读，需要时可以自己加，但不会被校验。下面两个示例原样存成文件，可以直接互相校验：

```bash
# 在视频项目目录下执行
python3 ~/.agents/skills/video-studio/scripts/validate_shots.py timeline.ir.json --timing timing.json
```

## 一、timeline.ir.json（分镜与时间轴）

```json
{
  "schema_version": "video-studio.ir.v1",
  "fps": 30,
  "resolution": [1920, 1080],
  "shots": [
    {
      "id": "S01",
      "start_frame": 0,
      "end_frame": 90,
      "render_kind": "code_motion_remotion",
      "density_tier": "atmosphere",
      "subject": { "kind": "text_only" },
      "motif": false,
      "location": "LOC-A",
      "camera": { "size": "MCU", "lens_mm": 50 },
      "motion_graphics_layer": { "max_text_words": 10, "formulas": [], "data_cards": [] },
      "audio": { "vo_segment_id": 1 }
    },
    {
      "id": "S02",
      "start_frame": 90,
      "end_frame": 270,
      "render_kind": "code_motion_remotion",
      "density_tier": "mechanism",
      "subject": { "kind": "code_graphic" },
      "location": "LOC-B",
      "camera": { "size": "WS", "lens_mm": 35 },
      "motion_graphics_layer": { "max_text_words": 20, "formulas": ["F = ma"], "data_cards": [] },
      "audio": { "vo_segment_id": 2 }
    },
    {
      "id": "S03",
      "start_frame": 270,
      "end_frame": 450,
      "render_kind": "code_motion_remotion",
      "density_tier": "climax",
      "subject": { "kind": "code_graphic" },
      "motif": true,
      "location": "LOC-A",
      "camera": { "size": "CU", "lens_mm": 85 },
      "audio": { "vo_segment_id": 3 }
    }
  ]
}
```

### 字段

| 字段 | 必填 | 说明 | 谁读 |
|------|------|------|------|
| `schema_version` | 是 | 字符串，目前写 `video-studio.ir.v1`，只检查有没有 | `validate_shots.py` |
| `fps` | 是 | 正数 | `validate_shots.py`、`qa_gate.py --ir`（用它把起始帧换成切点秒数） |
| `resolution` | 是 | `[宽, 高]`，两个正整数 | `validate_shots.py` |
| `shots` | 是 | 非空数组，按播放顺序排 | `validate_shots.py` |
| `shots[].id` | 是 | 镜头 ID，全片唯一 | `validate_shots.py` |
| `shots[].start_frame`、`end_frame` | 是 | 整数，`end_frame` 大于 `start_frame`；首镜从 0 开始，后一镜的起始帧等于前一镜的结束帧 | `validate_shots.py`、`qa_gate.py --ir` |
| `shots[].render_kind` | 是 | `code_motion_remotion`（Remotion 渲染）或 `code_motion`（其他代码渲染的镜头，例如整镜直接用 `3d-chladni-render` 的输出） | `validate_shots.py` |
| `shots[].subject.kind` | 是 | 这一镜画面里主要是什么，取值见下面「画面主体」一节 | `validate_shots.py` |
| `shots[].subject.asset` | 看 `kind` | 素材文件路径，一个字符串或字符串数组，相对视频项目根目录。`screen_capture`、`generated_image`、`generated_video`、`footage`、`model_3d` 必填，文件要已经存在；其余类型可不写，写了也查文件在不在 | `validate_shots.py` |
| `text_only_max_ratio`（顶层） | 否 | 纯文字镜头时长占全片的上限，0 到 1，默认 `0.30`。只有项目 `SPEC.md` 写明并经创作者确认走纯排版风格时才调高，调高后每次预检都会出一条 WARN | `validate_shots.py` |
| `shots[].density_tier` | 否 | `atmosphere`（氛围幕：不挂公式和数据卡，`max_text_words` 不超过 12）、`mechanism`（主视觉加单行标注）、`climax`（集中爆发，多图层） | `validate_shots.py` |
| `shots[].motion_graphics_layer` | 否 | 只在 `atmosphere` 镜头里检查：`formulas`、`data_cards` 必须为空，`max_text_words`（整数）不超过 12 | `validate_shots.py` |
| `shots[].location` | 否 | 场景名，用于相邻镜头构图重复提醒 | `validate_shots.py` |
| `shots[].camera` | 否 | `size`（景别）、`lens_mm`（焦段），用于相邻镜头构图重复提醒 | `validate_shots.py` |
| `shots[].motif` | 否 | `true` 表示刻意重复的母题镜头，不触发构图重复提醒 | `validate_shots.py` |
| `shots[].audio.vo_segment_id` | 否 | 对应 `timing.json` 里 `blocks[].id`，按字符串比较，`1` 和 `"1"` 视为同一个 | `validate_shots.py` |

`fps`、`resolution`、镜头的 `id`、`start_frame`、`end_frame` 其他脚本也会读，键名不要改。

### 画面主体（`subject.kind`）

`render_kind` 写这一镜用什么渲染，`subject.kind` 写观众在这一镜里主要看到什么。每镜必填，按画面里占主导的那一样如实写：

| 取值 | 画面里主要是什么 | 要登记素材文件 |
|------|------------------|----------------|
| `screen_capture` | 真实操作的录屏，或真实界面的截图 | 是 |
| `generated_image` | AI 生成的图（插画、场景、情境图） | 是 |
| `generated_video` | AI 生成的视频片段 | 是 |
| `footage` | 实拍、档案影像或照片 | 是 |
| `model_3d` | 三维模型文件，或预渲染好的三维片段 | 是 |
| `ui_rebuild` | 用代码照真实界面重建的产品界面和操作过程（光标、输入、输出、滚动） | 否，有参照截图或操作记录就登记 |
| `code_graphic` | 代码画出来的图形：机制示意、图表、地图、粒子、程序化三维等，图形是主体，文字只做标注 | 否 |
| `text_only` | 文字是主体：大字、金句、标题、清单、文字卡。文字旁边加了细线、进度条、数字跳动或色块，仍然算这一类 | 否 |

一镜里有多样东西时，按占画面最大、观众最先看的那一样写。素材文件放在项目目录里（例如 `public/assets/`），生成类素材旁边留一份提示词和模型记录。

纯文字镜头加起来的时长默认不超过全片的 30%（经验值，未验证）。这条防的是整片退化成文字排版：流程和其他检查都能过，画面里却没有任何内容。

### 预检规则

出现 ERROR 时 `validate_shots.py` 返回 1，加 `--report-only` 则只报告、返回 0。参数或输入文件有误返回 2。

| 级别 | 规则 |
|------|------|
| ERROR | 缺顶层字段；`fps` 或 `resolution` 不合法；`shots` 为空；镜头缺 `id` 或 `id` 重复；帧区间不合法；首镜不从 0 帧开始；相邻镜头帧区间有缺口或重叠；`render_kind`、`density_tier` 不在允许值内；氛围幕挂了公式、数据卡或文字超限；有镜头没写 `subject.kind` 或值不在允许值内；要登记素材的类型没写 `subject.asset`，或登记的文件不存在；纯文字镜头时长占比超过上限；`text_only_max_ratio` 不是 0 到 1 的数 |
| ERROR（传了 `--timing`） | `vo_segment_id` 不在 `blocks[].id` 里；取不到总时长；分镜总时长（最后一镜的 `end_frame` 除以 `fps`）与音频总时长相差超过 0.2 秒；含字幕时 `timing_source` 不是 `"word_aligned"`、字幕含禁止标点、单条字幕超过 16 视觉字、或字幕起止时间非法/越界 |
| WARN | 镜头数不少于 12 时，时长变异系数低于 0.30，或连续 5 镜时长差都在 15% 以内；相邻两镜 `location`、`camera.size`、`camera.lens_mm` 都相同且后一镜没有 `motif: true`；`ui_rebuild` 镜头没登记参照截图或操作记录；项目把 `text_only_max_ratio` 调到了 0.30 以上 |

预检结果里有一行「画面主体时长占比」，列出各类型占全片时长的比例，出样片前把这一行给创作者看。

0.2 秒、12 字、0.30、15% 这几个数是经验值，没有拿多期数据校准。0.2 秒按第 08 期能通过来定：该期成片的视频流是 6171 帧（205.7 秒），`v3_timing.json` 的 `totalDuration` 是 205.863 秒，相差 0.163 秒。

开场 0.25 秒内画面是否在动，`validate_shots.py` 不判断，由 `qa_gate.py` 的开场帧条核对。

### 已删除的字段

本文档最早一版示例里的 `project_id`、`master_clock`、`dominant_current`、`seams`、`external_layers`、`act`、`subjects`、`cam_idx`、`reads`、`action_from_frame_1`、`continuity`、`camera.move`、`motion_graphics_layer.component`、`aigc_spec`、`audio.bookmarks`、`audio.sfx`、`audio.bgm_state` 没有任何脚本读取，已从契约里删掉。旧文件里留着这些字段不影响校验。`asset-manifest.json` 和 AIGC、实拍相关的 `render_kind` 随对应路线一起移除，旧文件里还在用这些 `render_kind` 的会报 `invalid_render_kind`。生成图、生成视频、实拍和录屏现在都作为素材放进代码渲染的镜头里，用 `subject.kind` 和 `subject.asset` 声明，不再单独占一种 `render_kind`。

v3.6 之前写的 `timeline.ir.json` 没有 `subject`，重新预检会报 `missing_subject`，按上表给每镜补上再跑。

---

## 二、timing.json（配音产出的音频时钟）

由配音步骤（专家 3）产出，分镜以它为准。结构参考参照工程的 `timing.json`，由配音与混音脚本输出 `totalDuration` 等时间轴字段。

```json
{
  "fps": 30,
  "timing_source": "word_aligned",
  "totalDuration": 15.0,
  "totalFrames": 450,
  "cues": {
    "hook_keyword": { "time": 1.12, "frame": 34, "segId": 1 }
  },
  "blocks": [
    {
      "id": 1,
      "title": "hook",
      "voStart": 0.18,
      "voEnd": 2.65,
      "duration": 2.47,
      "gapAfter": 0.35,
      "subs": [{ "start": 0.18, "end": 2.65, "text": "示例开场短问句" }]
    },
    {
      "id": 2,
      "title": "mechanism",
      "voStart": 3.0,
      "voEnd": 8.4,
      "duration": 5.4,
      "gapAfter": 0.4,
      "subs": [
        { "start": 3.0, "end": 5.6, "text": "示例字幕第一句" },
        { "start": 5.8, "end": 8.4, "text": "示例字幕第二句" }
      ]
    },
    {
      "id": 3,
      "title": "payoff",
      "voStart": 8.8,
      "voEnd": 14.2,
      "duration": 5.4,
      "gapAfter": 0.8,
      "subs": [{ "start": 8.8, "end": 14.2, "text": "示例收尾短句" }]
    }
  ]
}
```

### 字段

| 字段 | 必填 | 说明 |
|------|------|------|
| `totalDuration` | 是 | 整条成片音频的总时长，单位秒，大于 0 的数字。脚本也接受 `total_duration` 和 `duration`，三个键依次尝试，都取不到就报 ERROR |
| `timing_source` | 有字幕时必填 | 必须为 `"word_aligned"`，表示字幕与分段时间戳来自 TTS 逐字时间戳对齐（如 `align_vo_subtitles.py`），禁止按字数线性估算 |
| `blocks` | 分镜写了 `vo_segment_id` 时必填 | 数组，一个元素对应一段连续配音 |
| `blocks[].id` | 同上 | 配音段编号，和分镜里的 `audio.vo_segment_id` 对应，按字符串比较 |
| `blocks[].subs[]` | 推荐必填 | 展示字幕数组（`start`、`end`、`text`）。`validate_shots.py` 强制校验无标点、单行视觉宽度 ≤ 16 字、时间递增且不越界 |
| `cues` | 推荐 | 关键视觉触发词的精确时间戳与帧号映射，供动效组件直接绑定，禁止手写硬编码帧偏移 |
| `fps`、`totalFrames`、`blocks[].segments` | 推荐 | 帧率、总帧数与逐段精确起止秒数 |

第 08 期的文件还有 `speechRate`、`narrationEnd`、`refsStart`、`titleStart`、`subtitles`，以及每段的 `wav`、`words`（逐字时间），是那一期配音脚本自己用的，不属于契约。
