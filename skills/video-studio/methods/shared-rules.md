---
title: 怎样保护版本、安排镜头并复查导出文件
type: method-library
version: 4.0
updated: 2026-12-15
---

# 按工程选用下列方法

命令在视频工程根目录执行。下文的 `$V` 指向本次读到的技能入口所在的真实目录，示例文件名换成当前版本。导出和报告使用新路径。

## 改旧版前保留可恢复的内容

可另存工程，也可用 [state_snapshot.py](../scripts/state_snapshot.py)。默认收录分镜、时钟等状态文件。源码按实际目录用 `--glob` 或项目的 `.video-studio/snapshot-files.txt` 指定。核对清单，单独保留原片、录音和素材，快照里的素材指纹不能恢复媒体文件。

```sh
python3 "$V/scripts/state_snapshot.py" save --project . --label before-edit --glob 'src/**/*.tsx'
python3 "$V/scripts/state_snapshot.py" list --project .
python3 "$V/scripts/state_snapshot.py" rollback --project . --snap before-edit --dry-run
```

最后一条仅预览，实际恢复前核对覆盖范围。`latest` 只指最近的手动快照。预检通过后的自动快照不能代替修改前版本。

## 机位与分镜

实物镜头按同件、同角度的参考看清可见部分。只调机位时保留原模型。讲到特征时对照原图与实际景别，转到无依据的背面就换视角或标成示意。先区分遮挡、照明、缩放与几何差异。

多版本叠化记下同时在画的素材。代码动画和预渲染片段按同一时钟取帧，检查起点、帧率与最后可见帧。排查代码动画时可用 [visual_deai_lint.py](../scripts/visual_deai_lint.py) 扫描随机数、样式过渡和重复动作，提示供回看。

## 时间线预检

已有[分镜与时钟格式](timeline-ir-schema.md)的项目用下列命令。对照帧区间和总长、实际素材、字幕和关键词。确认工程引用的文件就是登记的版本。只在确有对应时钟时提供它，缺时钟不能宣称已验证同步。

```sh
python3 "$V/scripts/validate_shots.py" timeline.ir.json --timing timing.json --snapshot
```

原生剪辑工程用项目时间线或导出清单核对同样适用的项目，保留起止点、源文件和实际音轨依据，无需转写两份 JSON。

## 导出检查

```sh
python3 "$V/scripts/qa_gate.py" final.mp4 --out-dir qa-new --ir timeline.ir.json
```

没有同版分镜时省略 `--ir`，另对照实际帧数和规格。截取片段要把时钟、切点和字幕移到片段起点。脚本适合有声成片，默认响度 −18 ±1 LUFS，真峰值不高于 −1 dBTP。另有交付目标时按约定设 `--target-lufs` 和 `--lufs-tol`。数值达标仍需听对白与环境声的关系。

查看 `qa_report.json` 的状态、失败、警告和证据图。退出码 1 表示失败，2 表示输入或调用错误。检查未完成、缺图或外部扫描缺失要说明。音视频等长仍可能整体错位，需对听片头、片中、片尾的同步点。对照亮度突变帧和相邻片段区分闪白、残帧与有意转场。

纯无声、透明通道等不适用该预设的交付，按约定用 ffprobe 查流和时间戳、FFmpeg 完整解码并扫描黑场和静帧，留存结果并抽帧检查画面和透明通道。不要为通过预设补造声轨或改掉指定格式。
