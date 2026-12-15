"""按分镜和口播触发词从实际视频取帧。可按镜头或登记的素材复核，不作审美判定。

python3 review_shots.py 成片.mp4 --ir timeline.ir.json --timing timing.json \
    --shot S01 --shot S02 --out-dir 临时复核
"""
from __future__ import annotations

import argparse
import math
from difflib import SequenceMatcher
from itertools import zip_longest
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from qa_gate import InputError, probe_media, sha256_file, stream_offset_warning
from state_snapshot import resolve_snapshot
from validate_shots import adjacent_singletons, cue_frame, load_json_object, subject_assets, subtitle_blocks, validate

def choose(shots, ids, asset):
    missing = set(ids) - {str(s["id"]) for s in shots}
    if missing:
        raise ValueError(f"分镜中没有这些镜头：{sorted(missing)}")
    selected = [s for s in shots if (not ids or str(s["id"]) in ids)
                and (not asset or asset in subject_assets(s["subject"]))]
    if not selected:
        raise ValueError(f"分镜未登记这份素材：{asset}")
    return selected

def moments(shot, cues, around=None, total=None, fps=None):
    start, end = shot["start_frame"], shot["end_frame"]
    plan = {} if around else {i: [] for i in (start, (start + end) // 2, end - 1)}
    for key in shot.get("cues", []):
        if around and key not in around:
            continue
        cue = cues[key]
        f = cue_frame(cue)
        plan.setdefault(f, []).append(key)
        if around:
            # 没有词尾证据时只看触发点相邻帧，不从文案长度猜持续时间。
            stop = cue.get("endFrame", f + 1) if isinstance(cue, dict) else f + 1
            if isinstance(cue, dict) and "endFrame" not in cue and "endTime" in cue:
                if not fps:
                    raise ValueError("按秒核对词尾时需要分镜帧率")
                stop = round(cue["endTime"] * fps)
            if type(stop) is not int or not f <= stop <= total:
                raise ValueError(f"「{key}」的 endFrame 无效，请核对配音时钟。")
            stop = max(f + 1, stop)
            for i in (f - 1, (f + stop) // 2, stop - 1, stop):
                if 0 <= i < total:
                    plan.setdefault(i, [])
    return dict(sorted(plan.items()))

def frame_window(shots, cues, start, end):
    """短区间跨镜时按实际帧号归属，保留前镜引用、在后镜才出现的触发词。"""
    if not 0 <= start < end <= shots[-1]["end_frame"]:
        raise ValueError("检查区间须在片内，起始帧小于结束帧（不含结束帧）")
    labels = {}
    for s in shots:
        for key in s.get("cues", []):
            labels.setdefault(cue_frame(cues[key]), {})[key] = None
    selected, plans = [], []
    for s in shots:
        lo, hi = max(start, s["start_frame"]), min(end, s["end_frame"])
        if lo < hi:
            selected.append(s)
            plans.append({i: list(labels.get(i, ())) for i in range(lo, hi)})
    return selected, plans

def frame_filter(frames):
    """平衡分支避免数百个关键词相加时超过 FFmpeg 的表达式深度。"""
    if len(frames) == 1:
        return f"eq(n,{frames[0]})"
    if frames[-1] - frames[0] + 1 == len(frames):
        return f"between(n,{frames[0]},{frames[-1]})"
    k = len(frames) // 2
    return f"if(lt(n,{frames[k]}),{frame_filter(frames[:k])},{frame_filter(frames[k:])})"

def extract(video, indices, fps, width, folder, total=None, crop=None):
    """从头解码，以显示顺序选帧。校对时间戳，避免把变帧率的帧号当成时钟。"""
    # 只看开头也要核对片尾。否则同帧率的短样片会被贴上正片首镜的名字。
    expected = set(indices)
    if total is not None:
        expected.add(total - 1)
    frames = sorted(expected)
    expr = frame_filter(frames)
    if total is not None:
        expr = f"if(gte(n,{total}),1,{expr})"
    # 放大缩略图找不到原像素。先按解码后的画幅取原图，再截局部，避免色度采样把奇数坐标挪到邻列。
    scale = "" if crop else f",scale={width}:-2"
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-v", "info", "-i", str(video),
            "-map", "0:v:0", "-vf", f"select='{expr}',showinfo=checksum=0{scale}",
            "-fps_mode", "passthrough", "-frames:v", str(len(frames) + int(total is not None)), "-start_number", "0",
            str(folder / "frame-%06d.png")]
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise ValueError(f"解码失败：{p.stderr[-400:]}")
    times = re.findall(r"\bpts_time:\s*([\d.eE+-]+)", p.stderr)
    if len(times) != len(frames):
        if total is not None:
            raise ValueError(f"无法核实分镜第 {total - 1} 帧恰为视频末帧。核对片源、版本与解码日志。")
        raise ValueError(f"要取 {len(frames)} 帧，只核实到 {len(times)} 个时间戳。核对版本、片长与分镜。")
    images = {}
    for pos, (frame, time) in enumerate(zip(frames, times)):
        path = folder / f"frame-{pos:06d}.png"
        if not path.is_file() or abs(float(time) * fps - frame) > 0.5:
            raise ValueError(f"第 {frame} 帧与解码时间 {time} 秒不符或缺图。核对帧率与时间轴。")
        if crop:
            from PIL import Image
            x0, y0, x1, y1 = crop
            with Image.open(path) as im:
                if not (0 <= x0 < x1 <= im.width and 0 <= y0 < y1 <= im.height):
                    raise ValueError(f"复核区域必须在实际画幅 {im.width}×{im.height} 内，左上角小于右下角。")
                patch = im.crop(crop)
            patch.save(path)
        images[frame] = path
    return images

def sheet(images, frames, fps, out, captions=None):
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(images[frames[0]]) as first:
        w, h = first.size
    cols = min(3, len(frames))
    rows = (len(frames) + cols - 1) // cols
    page = Image.new("RGB", (cols * w, rows * (h + 30)), "#151515")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default()
    for idx, frame in enumerate(frames):
        x, y = idx % cols * w, idx // cols * (h + 30)
        with Image.open(images[frame]) as im:
            page.paste(im, (x, y))
        label = captions[idx] if captions else f"f{frame}   {frame / fps:.3f}s"
        draw.text((x + 6, y + h + 7), label, fill="white", font=font)
    page.save(out, quality=94, subsampling=0)

def narration(timing, start, end, fps):
    return " / ".join(row["text"] for block in subtitle_blocks(timing)
                      for row in block.get("subs") or []
                      if row.get("text") and row["start"] < end/fps and row["end"] > start/fps)

def subtitle_differences(path, timing):
    """按毫秒复核同语言外置字幕。用未变的条目定位，避免漏一句后整轨都显示错位。"""
    from retention_align import load_srt

    def entry(row):
        return round(row["start"] * 1000), round(row["end"] * 1000), row["text"].strip()

    def describe(rows, index):
        if index is None:
            return "缺失"
        a, b, text = rows[index]
        return f"第 {index+1} 条 {a/1000:.3f}–{b/1000:.3f}s「{text}」"

    clock = [entry(row) for block in subtitle_blocks(timing) for row in block.get("subs") or []]
    sidecar = [entry(row) for row in load_srt(path)]
    if not clock or not sidecar:
        raise ValueError("请提供有展示字幕的 --timing 和同语种非空 --srt")
    blocks = re.split(r"\n\s*\n+", path.read_text(encoding="utf-8-sig").strip())
    if len(blocks) != len(sidecar):
        raise ValueError(f"SRT 含 {len(blocks)} 个区块，只读到 {len(sidecar)} 条。请核对空行、时间码和箭头。")
    for number, (start, end, text) in enumerate(sidecar, 1):
        if not 0 <= start < end or not text:
            raise ValueError(f"SRT 第 {number} 条缺少有效的起止时间或正文。")
    changes = []
    for op, i, j, k, l in SequenceMatcher(None, clock, sidecar, autojunk=False).get_opcodes():
        if op != "equal":
            for a, b in zip_longest(range(i, j), range(k, l)):
                changes.append(f"时钟 {describe(clock, a)}，SRT {describe(sidecar, b)}")
    return changes

def fingerprint(path, root, snapshot):
    digest = sha256_file(path)
    if snapshot is None:
        return digest
    try:
        key = path.resolve().relative_to(root).as_posix()
    except ValueError:
        return digest + "  项目外文件，快照未收录"
    saved = snapshot["files"].get(key, {}).get("sha256")
    if not saved:
        return digest + "  快照未收录"
    if saved != digest:
        return f"{digest}  与快照不同（原 {saved}）"
    return digest + "  与快照一致"

def frame_differences(images, indices):
    """逐帧平均绝对差（缩略图 RGB），只定位可疑区间，不据此裁决停顿是否合理。"""
    from PIL import Image, ImageChops, ImageStat
    previous, differences = None, {}
    for frame in indices:
        with Image.open(images[frame]) as im:
            current = im.convert("RGB")
        if previous is not None:
            delta = ImageChops.difference(previous, current)
            differences[frame] = sum(ImageStat.Stat(delta).mean) / 3
        previous = current
    return differences

def patch_signature(image, zoom=1.):
    """分区去掉亮度和对比度的差异。只找构图相近的候选，不识别内容或文件身份。"""
    from PIL import Image
    w, h = image.size
    x, y = (1 - 1/zoom)*w/2, (1 - 1/zoom)*h/2
    pixels = image.convert("L").resize((64, 36), Image.Resampling.BILINEAR, box=(x, y, w-x, h-y)).tobytes()
    result = bytearray()
    for i in range(2, 34, 8):
        for j in range(0, 64, 8):
            tile = b"".join(pixels[k:k+8] for k in range(64*i+j, 64*(i+8)+j, 64))
            mean = sum(tile) / 64
            variance = sum(x*x for x in tile) / 64 - mean*mean
            scale = 23 / math.sqrt(1 + variance)
            result.extend(max(0, min(255, int((x - mean)*scale + 128.5))) for x in tile)
    return Image.frombytes("L", (64, 32), bytes(result))

def closest_frames(query, candidates):
    from PIL import ImageChops
    errors = {}
    for frame, patch in candidates.items():
        histogram = ImageChops.difference(query, patch).histogram()
        errors[frame] = sum(n*i*i for i, n in enumerate(histogram))
    if len(set(errors.values())) <= 1 or query.getextrema()[0] == query.getextrema()[1]:
        return [], 0
    best = min(errors.values())
    ties = [i for i in errors if errors[i] == best]
    if len(ties) > 1:
        return [ties[0], ties[-1]], len(ties)
    return sorted(errors, key=errors.get)[:2], 1

def source_pairs(source, zoom, width, images, fps, folder, output, lines):
    """在指定源片区间找相似帧，同一行保留实际成片和两张源图，避免只展示支持某个答案的证据。"""
    from PIL import Image
    path, start, end = source
    source_fps = probe_media(path)["fps"]
    if source_fps <= 0:
        raise ValueError("无法核实源片帧率")
    raw = folder / "source"
    raw.mkdir()
    original = extract(path, range(start, end), source_fps, width, raw)
    signatures = {}
    with Image.open(next(iter(images.values()))) as im:
        aspect = im.size
    for i, frame in original.items():
        with Image.open(frame) as im:
            if im.size != aspect:
                raise ValueError("源片与成片画幅不同，请先核对取景和裁切")
            signatures[i] = patch_signature(im, zoom)
    lines.append(f"源片候选 [{start}, {end})，{source_fps} fps。比对时源片居中放大 {zoom:g} 倍，拼图显示原画幅。")
    lines.append("每行左侧是成片，右侧是区间内明暗结构最接近的两个源帧。无关素材也可能被选中。按渲染代码复核路径、缩放、速度和叠化。")
    group, labels = [], []
    for f, path in sorted(images.items()):
        with Image.open(path) as im:
            matches, ties = closest_frames(patch_signature(im), signatures)
        if not matches:
            lines.append(f"成片 f{f} 缺少可区分的结构，无法定位源帧")
            continue
        note = f"，有 {ties} 帧并列，仅列首尾" if ties > 1 else ""
        lines.append(f"成片 f{f} 对照源帧 {matches[0]}、{matches[1]}{note}")
        group.append(path)
        labels.append(f"OUT f{f}   {f / fps:.3f}s")
        for m in matches:
            group.append(original[m])
            labels.append(f"SRC f{m}   {m / source_fps:.3f}s")
    for i in range(0, len(group), 9):
        name = f"source-{i//9 + 1:03d}.jpg"
        rows = group[i:i+9]
        sheet(rows, list(range(len(rows))), fps, output / name, labels[i:i+9])
        lines.append(name)

def review(args):
    sources = [args.ir, args.timing, args.srt, args.video]
    if args.source:
        sources.append(args.source[0])
    versions = {p: sha256_file(p) for p in sources if p}
    ir = load_json_object(args.ir, "分镜")
    timing = load_json_object(args.timing, "配音时钟") if args.timing else {}
    root = (args.project or args.ir.parent).resolve()
    result = validate(ir, timing if args.timing else None, root)
    if result["errors"]:
        e = result["errors"][0]
        raise ValueError(f"先核对分镜预检结果。{e['shot_id'] or ''} {e['msg']}")
    shots = choose(ir["shots"], args.shot, args.asset)
    if any(s.get("cues") for s in shots) and not args.timing:
        raise ValueError("所选镜头引用了触发词，请提供 --timing。")
    fps = ir["fps"]
    media = probe_media(args.video)
    if abs(media["fps"] - fps) > 0.01:
        raise ValueError("分镜和视频帧率不一致，不能按同一帧号对照。")
    cues = timing.get("cues", {})
    if args.around:
        missing = set(args.around) - {k for s in shots for k in s.get("cues", [])}
        if missing:
            raise ValueError(f"分镜没有引用这些触发词：{sorted(missing)}")
        shots = [s for s in shots if set(s.get("cues", [])) & set(args.around)]
    if args.frames:
        shots, plans = frame_window(shots, cues, *args.frames)
    else:
        plans = [moments(s, cues, args.around, result["summary"]["total_frames"], fps) for s in shots]
    if not args.around and not args.frames:
        for block in subtitle_blocks(timing):
            for prev, cur in adjacent_singletons(block.get("subs") or []):
                for row in (prev, cur):
                    f = round((row["start"] + row["end"]) * fps / 2)
                    for shot, plan in zip(shots, plans):
                        if shot["start_frame"] <= f < shot["end_frame"]:
                            plan.setdefault(f, [])
    indices = sorted({i for plan in plans for i in plan})
    snapshot = resolve_snapshot(root, args.compare_snapshot)[1] if args.compare_snapshot else None
    lines = ["按帧号抽取的画面。素材指纹来自当前登记文件，不能证明渲染时实际调用了它。",
             f"视频 {args.video}  {media['width']}×{media['height']}  {fps} fps",
             f"视频 SHA256 {versions[args.video]}"]
    offset = stream_offset_warning(media)
    if offset:
        lines.append("提醒 " + offset)
        print("提醒 " + offset)
    if snapshot:
        lines.append(f"对照快照清单 {snapshot['id']}，只比指纹，不回滚文件。")
    lines.append(f"分镜 {args.ir}  {fingerprint(args.ir, root, snapshot)}")
    if args.timing:
        lines.append(f"时钟 {args.timing}  {fingerprint(args.timing, root, snapshot)}")
    if args.srt:
        changes = subtitle_differences(args.srt, timing)
        lines.append(f"字幕 {args.srt}  {fingerprint(args.srt, root, snapshot)}")
        lines.append(f"全轨逐条核对，外置字幕与时钟相差 {len(changes)} 条。未识别画面内嵌文字。")
        lines.extend(changes)
        if changes:
            print(f"提醒：外置字幕有 {len(changes)} 处差异。首处为{changes[0]}")
    for w in result["warnings"]:
        lines.append(f"提醒 {w['shot_id'] or ''} {w['msg']}")
    assets = {}
    for shot in shots:
        for name in subject_assets(shot["subject"]):
            assets.setdefault(name, []).append(str(shot["id"]))
    for name, ids in assets.items():
        path = root / Path(name).expanduser()
        lines.append(f"素材 {name}  {fingerprint(path, root, snapshot)}  所选镜头 {'、'.join(ids)}")
    dest = args.out_dir
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("输出目录已有内容，请另选空目录，避免混用不同版本的抽帧。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as folder:
        images = extract(args.video, indices, fps, args.width, Path(folder),
                         total=result["summary"]["total_frames"], crop=args.crop)
        if args.crop:
            x0, y0, x1, y1 = args.crop
            lines.append(f"原画幅局部 x=[{x0}, {x1})，y=[{y0}, {y1})，原像素 {x1-x0}×{y1-y0}。")
        differences = frame_differences(images, indices) if args.frames else {}
        if args.frames:
            area = "上述局部" if args.crop else f"宽 {args.width} 像素缩略图"
            lines.append(f"逐帧对照区间 [{args.frames[0]}, {args.frames[1]})。帧差为{area}的 RGB 平均绝对差，含区域内所有可见图层。")
        output = Path(folder) / "review"
        output.mkdir()
        for num, (shot, plan) in enumerate(zip(shots, plans), 1):
            start, end = shot["start_frame"], shot["end_frame"]
            subject = shot["subject"]
            desc = shot.get("action") or shot.get("description") or subject.get("description") or subject.get("desc", "")
            lines.append(f"\n{shot['id']}  [{start}, {end})  {desc}")
            lines.append("主体 " + shot["subject"]["kind"] + "  " + "、".join(subject_assets(shot["subject"])))
            spoken = narration(timing, min(plan), max(plan)+1, fps) if args.frames else narration(timing, start, end, fps)
            if spoken:
                lines.append("时钟内重叠的字幕 " + spoken)
            frames = sorted(plan)
            for offset in range(0, len(frames), 9):
                group = frames[offset:offset+9]
                name = f"shot-{num:03d}-{offset//9+1:02d}.jpg"
                sheet(images, group, fps, output / name)
                lines.append(name)
                for frame in group:
                    terms = []
                    for key in plan[frame]:
                        cue = cues[key]
                        phrase = cue.get("phrase", "") if isinstance(cue, dict) else ""
                        terms.append(f"{key} {phrase}".strip())
                    flag = "" if start <= frame < end else "（跨镜）"
                    delta = f"与前帧差 {differences[frame]:.3f}  " if frame in differences else ""
                    subtitle = narration(timing, frame, frame + 1, fps) if args.around else ""
                    context = f"  本帧时钟字幕「{subtitle}」" if subtitle else ""
                    lines.append(f"  f{frame}  {frame/fps:.3f}s  {delta}{flag}{'、'.join(terms)}{context}".rstrip())
        if args.source:
            source = args.source[0]
            lines.append(f"对照源片 {source}  {fingerprint(source, root, snapshot)}")
            # extract 还会取全片最后一帧核实片长，不能把那一帧塞进选定的镜头。
            selected = {i: images[i] for i in indices}
            source_pairs(args.source, args.source_zoom, args.width, selected, fps, Path(folder), output, lines)
        for source, before in versions.items():
            if not source.is_file() or sha256_file(source) != before:
                raise ValueError(f"抽帧期间文件已被替换或移除，请用同一版本复查：{source}")
        (output / "index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        output.rename(dest)
    print(f"{len(shots)} 镜，{len(indices)} 个独立帧。对照 {dest / 'index.txt'} 回看原片。")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--ir", type=Path, required=True)
    ap.add_argument("--timing", type=Path)
    ap.add_argument("--srt", type=Path, help="可选，对照同一语种的外置字幕与配音时钟")
    ap.add_argument("--project", type=Path, help="素材与快照的根目录，默认使用分镜所在目录")
    ap.add_argument("--compare-snapshot", help="对照已有快照 ID 或标签，标出分镜、时钟和所选素材的变化")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--shot", action="append", default=[], help="分镜 ID，可重复。默认取全部镜头")
    group.add_argument("--asset", help="按 subject.asset 的原始路径查找所有引用镜头")
    group.add_argument("--around", action="append", help="按分镜引用的键名核对词前、词中与词后，可重复")
    group.add_argument("--frames", type=int, nargs=2, metavar=("START", "END"),
                       help="逐帧复核短区间，含起始帧，不含结束帧。每帧都将出图")
    size = ap.add_mutually_exclusive_group()
    size.add_argument("--width", type=int, default=480, help="每帧宽度，默认 480 像素")
    size.add_argument("--crop", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
                      help="在实际画幅中按原像素截取指定区域，不含右边和下边，不缩放")
    ap.add_argument("--source", nargs=3, metavar=("FILE", "START", "END"),
                    help="从同画幅源视频指定区间找候选帧，不含结束帧。仅供目视核对")
    ap.add_argument("--source-zoom", type=float, help="源片在合成时的居中放大倍率，默认 1")
    ap.add_argument("--out-dir", type=Path, required=True, help="新目录或空目录")
    args = ap.parse_args()
    if args.source_zoom is not None and not args.source:
        ap.error("--source-zoom 需同时给出 --source")
    if args.source:
        if args.crop:
            ap.error("请先用整幅选择源帧，再单独用 --crop 复核局部")
        try:
            path, start, end = args.source
            args.source = (Path(path), int(start), int(end))
        except ValueError:
            ap.error("--source 的起止帧须为整数")
        if args.source[1] < 0 or args.source[2] - args.source[1] < 2:
            ap.error("--source 需要片内至少两个连续帧")
        args.source_zoom = 1. if args.source_zoom is None else args.source_zoom
        if not math.isfinite(args.source_zoom) or args.source_zoom < 1:
            ap.error("居中放大倍率必须是至少 1 的有限数")
    if args.width <= 0:
        ap.error("抽帧宽度必须为正整数")
    try:
        review(args)
    except (InputError, OSError, ValueError, ImportError, OverflowError) as exc:
        ap.error(str(exc))

if __name__ == "__main__":
    main()
