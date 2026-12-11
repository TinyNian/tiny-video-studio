#!/usr/bin/env python3
"""分镜预检：校验 timeline.ir.json，可对照 timing.json 的总时长，校验通过后可留快照（只用标准库）。

在视频项目目录下执行：
  python3 ~/.agents/skills/video-studio/scripts/validate_shots.py timeline.ir.json --timing timing.json [--snapshot]

ERROR（FAIL）：结构缺字段、镜头 ID 重复或缺失、帧区间不连续、首镜不从 0 帧起、render_kind 不在允许值内、
  氛围幕挂了公式或数据卡、vo_segment_id 在 timing.json 里找不到、分镜总时长与音频总时长相差超过 0.2 秒、
  传了 --timing 却取不到总时长；镜头没声明画面主体 subject.kind 或值不在允许值内、声明要用素材的镜头
  素材文件不存在、纯文字镜头的时长占比超过上限（默认 30%）。
WARN：节奏过于平均、相邻镜头构图重复、单镜过长（未标 long_take）、整片镜头密度过低、重建界面没登记参照截图或操作记录、
  项目放宽了纯文字镜头上限。只提醒，不影响退出码。
开场 0.25 秒内画面是否在动，脚本不判断，由 qa_gate.py 的开场帧条核对。

退出码：0 通过（含 WARN）；1 有 ERROR；2 参数或输入文件有误。`--report-only` 时有 ERROR 也返回 0。
`--snapshot`：没有 ERROR 时调用 state_snapshot.py 存一个自动快照。要把源码带进快照，在项目里写
`.video-studio/snapshot-files.txt`（每行一个相对路径或 glob），或临时用 `--snapshot-glob`。
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import sys
from typing import Any

VALID_RENDER_KINDS = {"code_motion_remotion", "code_motion"}
VALID_DENSITY_TIERS = {"atmosphere", "mechanism", "climax"}
# 画面主体：这一镜画面里主要是什么。前五种必须登记素材文件，渲染前文件要已经在项目里
SUBJECT_KINDS_NEED_ASSET = {"screen_capture", "generated_image", "generated_video", "footage", "model_3d"}
SUBJECT_KINDS_NO_ASSET = {"ui_rebuild", "code_graphic", "text_only"}
VALID_SUBJECT_KINDS = SUBJECT_KINDS_NEED_ASSET | SUBJECT_KINDS_NO_ASSET
TEXT_ONLY_MAX_RATIO = 0.30  # 纯文字镜头时长占全片的默认上限，经验值，未验证；项目可在 IR 顶层写 text_only_max_ratio 改
ATMOSPHERE_MAX_TEXT = 12  # 氛围幕文字上限，经验值，未验证
DRIFT_TOLERANCE_SEC = 0.2  # 分镜总时长与音频总时长的允许误差，经验值；第 08 期成片 205.7 秒对 totalDuration 205.863 秒，相差 0.163 秒
MAX_SINGLE_SHOT_SEC = 15.0  # 单镜超过该时长且未显式标 long_take:true 时发出警告，防静态图文/PPT 拖镜
MIN_TOTAL_FOR_DENSITY_SEC = 30.0  # 片长达到该秒数后检查整片平均镜长
MAX_MEAN_SHOT_SEC = 12.0  # 平均每镜超过该时长时提醒镜头密度过低
DURATION_KEYS = ("totalDuration", "total_duration", "duration")
SUB_MAX_VISUAL_LEN = 16.5  # 展示字幕单行最大视觉字数（汉字 1.0，半角字符 0.55，16 字宽留 0.5 容差）
# 展示字幕禁止出现的标点（小数点 6.6、百分号 15%、型号连字符 Type-C 与斜杠 I/O 放行）
FORBIDDEN_SUB_PUNCT_RE = re.compile(r"[，。？！；：、…—–｜“”‘’\"'《》〈〉【】\[\]（）(),?!;:]|(?<!\d)\.(?!\d)")


def sub_visual_len(text: str) -> float:
    return sum(0.55 if re.match(r"[\x00-\xff·]", ch) else 1.0 for ch in text)


def as_dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def subject_assets(subject: dict[str, Any]) -> list[str] | None:
    """取 subject.asset：一个路径或路径数组。写法不对返回 None，没写返回空列表。"""
    raw = subject.get("asset")
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw] if raw.strip() else None
    if isinstance(raw, list) and raw and all(isinstance(x, str) and x.strip() for x in raw):
        return list(raw)
    return None


def read_total_duration(timing: dict[str, Any]) -> float | None:
    """从 timing.json 顶层取总时长（秒）；三个键依次尝试，取不到或不是正数返回 None。"""
    for key in DURATION_KEYS:
        v = timing.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return float(v)
    return None


def validate(
    ir: dict[str, Any],
    timing: dict[str, Any] | None = None,
    base_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """base_dir 是视频项目根目录，subject.asset 的相对路径从这里算；不传则不查素材文件在不在。"""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def err(rule: str, msg: str, shot_id: str | None = None) -> None:
        errors.append({"level": "ERROR", "rule": rule, "shot_id": shot_id, "msg": msg})

    def warn(rule: str, msg: str, shot_id: str | None = None) -> None:
        warnings.append({"level": "WARNING", "rule": rule, "shot_id": shot_id, "msg": msg})

    # 1. 顶层结构
    for k in ("schema_version", "fps", "resolution", "shots"):
        if k not in ir:
            err("missing_top_field", f"缺少必填顶层字段 `{k}`。")
    fps = ir.get("fps", 30)
    if not isinstance(fps, (int, float)) or isinstance(fps, bool) or fps <= 0:
        err("invalid_fps", f"`fps` 必须为正数，当前为 {fps}。")
        fps = 30
    res = ir.get("resolution")
    if not (isinstance(res, list) and len(res) == 2 and all(isinstance(x, int) and x > 0 for x in res)):
        err("invalid_resolution", f"`resolution` 必须为 [width, height] 正整数对，当前为 {res}。")

    shots = ir.get("shots")
    if not isinstance(shots, list) or not shots:
        err("empty_shots", "`shots` 必须是非空数组。")
        shots = []

    # 2. timing.json：总时长、配音段 ID 与字幕硬门禁（无标点、短句上限、字级时间戳）
    audio_total_dur: float | None = None
    vo_ids: set[str] = set()
    if timing is not None:
        audio_total_dur = read_total_duration(timing)
        if audio_total_dur is None:
            err("timing_no_duration", f"timing.json 顶层取不到总时长：需要 {' / '.join(DURATION_KEYS)} 之一，单位秒、大于 0 的数字。")
        has_any_subs = False
        punct_hits: list[str] = []
        long_hits: list[str] = []
        time_hits: list[str] = []
        for blk in timing.get("blocks") or []:
            if not isinstance(blk, dict):
                continue
            bid = blk.get("id")
            if bid is not None:
                vo_ids.add(str(bid))
            b_start = blk.get("voStart")
            b_end = blk.get("voEnd")
            for si, sub in enumerate(blk.get("subs") or []):
                has_any_subs = True
                if not isinstance(sub, dict):
                    continue
                txt = str(sub.get("text") or "").strip()
                st, ed = sub.get("start"), sub.get("end")
                if not (isinstance(st, (int, float)) and isinstance(ed, (int, float)) and ed > st):
                    time_hits.append(f"block {bid} sub#{si + 1}: start={st}, end={ed}")
                elif isinstance(b_start, (int, float)) and isinstance(b_end, (int, float)):
                    if st < b_start - 0.15 or ed > b_end + 0.15:
                        time_hits.append(f"block {bid} sub#{si + 1} [{st:.2f}-{ed:.2f}] 超出块 [{b_start:.2f}-{b_end:.2f}]")
                if FORBIDDEN_SUB_PUNCT_RE.search(txt):
                    punct_hits.append(f"「{txt}」")
                vlen = sub_visual_len(txt)
                if vlen > SUB_MAX_VISUAL_LEN:
                    long_hits.append(f"「{txt}」({vlen:.1f}字)")
        if has_any_subs:
            ts_src = timing.get("timing_source")
            if ts_src != "word_aligned":
                err(
                    "subtitle_not_word_aligned",
                    f"timing.json 包含字幕，但 timing_source={ts_src!r}（必须为 'word_aligned'，严禁按字数估算字幕时间；请用 align_vo_subtitles.py 生成）。",
                )
            if punct_hits:
                sample = "、".join(punct_hits[:5])
                err("subtitle_has_punctuation", f"共 {len(punct_hits)} 条展示字幕含禁止标点（示例：{sample}）。展示字幕必须零标点。")
            if long_hits:
                sample = "、".join(long_hits[:5])
                err("subtitle_too_long", f"共 {len(long_hits)} 条展示字幕超过 {SUB_MAX_VISUAL_LEN:.1f} 视觉字（示例：{sample}）。请按语义与气口拆短。")
            if time_hits:
                sample = "；".join(time_hits[:5])
                err("subtitle_time_invalid", f"共 {len(time_hits)} 条字幕时间戳非法或越界（示例：{sample}）。")

    # 3. 逐镜校验
    seen_ids: set[str] = set()
    prev_end: int | None = None
    prev_shot: dict[str, Any] | None = None
    durations_sec: list[float] = []
    subject_frames: dict[str, int] = {}
    no_subject_ids: list[str] = []

    for idx, s in enumerate(shots):
        if not isinstance(s, dict):
            err("invalid_shot", f"第 {idx + 1} 个镜头不是对象。")
            continue
        if s.get("id") in (None, ""):
            err("missing_shot_id", f"第 {idx + 1} 个镜头缺少 `id`。")
        sid = str(s.get("id") or f"index_{idx}")
        if sid in seen_ids:
            err("duplicate_shot_id", f"镜头 ID `{sid}` 重复。", sid)
        seen_ids.add(sid)

        sf, ef = s.get("start_frame"), s.get("end_frame")
        if not (isinstance(sf, int) and isinstance(ef, int) and sf >= 0 and ef > sf):
            err("invalid_frame_range", f"帧区间非法：start_frame={sf}, end_frame={ef}。", sid)
            continue

        if idx == 0:
            if sf != 0:
                err("first_shot_not_zero", f"首镜必须从第 0 帧开始，当前为 {sf}。", sid)
        elif prev_end is not None and sf != prev_end:
            err("frame_gap_or_overlap", f"与上一镜不连续：上一镜结束于 {prev_end}，本镜起于 {sf}。", sid)
        prev_end = ef
        shot_dur = (ef - sf) / fps
        durations_sec.append(shot_dur)

        if shot_dur > MAX_SINGLE_SHOT_SEC and not s.get("long_take", False):
            warn(
                "shot_too_long",
                f"单镜时长 {shot_dur:.1f}s 超过 {MAX_SINGLE_SHOT_SEC:.0f}s，易退化成静态图文或 PPT；请按视觉状态拆镜，如确系刻意设计的一镜到底空间运镜请在镜头上显式标 `long_take: true`。",
                sid,
            )

        rkind = s.get("render_kind")
        if rkind not in VALID_RENDER_KINDS:
            err("invalid_render_kind", f"未知 render_kind `{rkind}`，允许值：{sorted(VALID_RENDER_KINDS)}。", sid)

        tier = s.get("density_tier")
        if tier and tier not in VALID_DENSITY_TIERS:
            err("invalid_density_tier", f"未知 density_tier `{tier}`，允许值：atmosphere / mechanism / climax。", sid)
        if tier == "atmosphere":
            mg = as_dict(s.get("motion_graphics_layer"))
            if mg.get("formulas") or mg.get("data_cards"):
                err("atmosphere_overload", "density_tier=atmosphere 的镜头不能挂公式或数据卡片。", sid)
            words = mg.get("max_text_words")
            if isinstance(words, int) and words > ATMOSPHERE_MAX_TEXT:
                err("atmosphere_text_too_dense", f"氛围幕 max_text_words={words}，超过 {ATMOSPHERE_MAX_TEXT}。", sid)

        subject = as_dict(s.get("subject"))
        skind = subject.get("kind")
        if skind in (None, ""):
            no_subject_ids.append(sid)
        elif skind not in VALID_SUBJECT_KINDS:
            err("invalid_subject_kind", f"未知 subject.kind `{skind}`，允许值：{sorted(VALID_SUBJECT_KINDS)}。", sid)
        else:
            subject_frames[skind] = subject_frames.get(skind, 0) + (ef - sf)
            assets = subject_assets(subject)
            if assets is None:
                err("invalid_subject_asset", "subject.asset 必须是一个非空路径字符串，或非空的路径数组。", sid)
            elif skind in SUBJECT_KINDS_NEED_ASSET and not assets:
                err(
                    "subject_asset_missing",
                    f"subject.kind={skind} 的镜头必须在 subject.asset 登记素材文件（相对项目根目录的路径），素材先到位再渲染。",
                    sid,
                )
            elif base_dir is not None:
                lost = [a for a in assets if not (base_dir / pathlib.Path(a).expanduser()).exists()]
                if lost:
                    err("subject_asset_missing", f"登记的素材文件不存在：{'、'.join(lost)}（从 {base_dir} 起算）。", sid)
            if skind == "ui_rebuild" and assets == []:
                warn("ui_rebuild_no_ref", "重建界面没有在 subject.asset 登记参照的真实截图或操作记录，容易凭空编界面；有就登记上。", sid)

        vo_id = as_dict(s.get("audio")).get("vo_segment_id")
        if timing is not None and vo_id is not None and str(vo_id) not in vo_ids:
            err("missing_vo_segment", f"vo_segment_id `{vo_id}` 不在 timing.json 的 blocks 里（现有 id：{sorted(vo_ids) or '无'}）。", sid)

        # 相邻镜头同场景、同景别、同焦段，且都没标 motif，提醒一下
        if prev_shot and not s.get("motif", False):
            p_cam, c_cam = as_dict(prev_shot.get("camera")), as_dict(s.get("camera"))
            if (
                prev_shot.get("location")
                and prev_shot.get("location") == s.get("location")
                and p_cam.get("size")
                and p_cam.get("size") == c_cam.get("size")
                and p_cam.get("lens_mm") == c_cam.get("lens_mm")
            ):
                warn("repeated_framing", f"与上一镜（{prev_shot.get('id')}）景别和焦段相同；如果是刻意的母题，设 motif:true，否则错开景别。", sid)
        prev_shot = s

    # 4. 分镜总时长对照音频总时长
    total_video_sec = (prev_end or 0) / fps
    if audio_total_dur is not None and shots:
        drift = abs(total_video_sec - audio_total_dur)
        if drift > DRIFT_TOLERANCE_SEC:
            err("audio_video_duration_drift", f"分镜总时长 {total_video_sec:.3f}s，音频总时长 {audio_total_dur:.3f}s，相差 {drift:.3f}s，超过 {DRIFT_TOLERANCE_SEC}s。")

    # 5. 画面主体：每镜都要声明，纯文字镜头的时长占比不能超过上限
    if no_subject_ids:
        sample = "、".join(no_subject_ids[:8]) + ("…" if len(no_subject_ids) > 8 else "")
        err(
            "missing_subject",
            f"共 {len(no_subject_ids)} 镜没有声明画面主体（{sample}）。每镜写 `subject.kind`，说明画面里主要是什么，"
            f"允许值：{sorted(VALID_SUBJECT_KINDS)}。文字是主体的镜头如实写 text_only，不拿线条、进度条和数字充当图形。",
        )
    text_max = ir.get("text_only_max_ratio", TEXT_ONLY_MAX_RATIO)
    if not isinstance(text_max, (int, float)) or isinstance(text_max, bool) or not 0 <= text_max <= 1:
        err("invalid_text_only_max_ratio", f"`text_only_max_ratio` 必须是 0 到 1 之间的数，当前为 {text_max!r}。")
        text_max = TEXT_ONLY_MAX_RATIO
    elif text_max > TEXT_ONLY_MAX_RATIO:
        warn(
            "text_only_ratio_relaxed",
            f"本项目把纯文字镜头的时长上限从默认 {TEXT_ONLY_MAX_RATIO:.0%} 放宽到 {text_max:.0%}；"
            "这个数要和 SPEC.md「画面主体与素材来源」一致，并且是创作者确认过的。",
        )
    total_frames = prev_end or 0
    subject_mix = {k: round(v / total_frames, 3) for k, v in sorted(subject_frames.items())} if total_frames else {}
    text_ratio = subject_mix.get("text_only", 0.0)
    if text_ratio > text_max + 1e-9:
        err(
            "text_only_share_too_high",
            f"纯文字镜头占全片时长 {text_ratio:.0%}，超过上限 {text_max:.0%}。回到分镜给这些镜头配画面主体"
            "（录屏、真实界面、生成图或视频、实拍、三维、代码图形），不靠改标签过关。",
        )

    # 6. 节奏与镜头密度提醒
    if total_video_sec >= MIN_TOTAL_FOR_DENSITY_SEC and durations_sec:
        mean_all = sum(durations_sec) / len(durations_sec)
        has_long_take = any(isinstance(s, dict) and s.get("long_take", False) for s in shots)
        if mean_all > MAX_MEAN_SHOT_SEC and not has_long_take:
            warn(
                "low_shot_density",
                f"全片 {total_video_sec:.1f}s 仅拆了 {len(durations_sec)} 镜（平均 {mean_all:.1f}s/镜，超过 {MAX_MEAN_SHOT_SEC:.0f}s），视觉切分过粗；请回到分镜重排节奏，或对刻意一镜到底的镜头显式标 `long_take: true`。",
            )

    if len(durations_sec) >= 12:
        mean_d = sum(durations_sec) / len(durations_sec)
        std_d = math.sqrt(sum((d - mean_d) ** 2 for d in durations_sec) / len(durations_sec))
        cv = std_d / mean_d if mean_d > 0 else 0.0
        if cv < 0.30:
            warn("flat_shot_rhythm_cv", f"全片 {len(durations_sec)} 镜时长变异系数 CV={cv:.2f}（低于 0.30），节奏可能偏平。")
        run_even = 1
        for i in range(1, len(durations_sec)):
            if abs(durations_sec[i] - durations_sec[i - 1]) / durations_sec[i - 1] <= 0.15:
                run_even += 1
                if run_even == 5:
                    warn("five_even_shots_run", f"第 {i - 3}–{i + 1} 镜连续 5 镜时长差都在 15% 内，建议错开。")
            else:
                run_even = 1

    return {
        "status": "FAIL" if errors else ("WARN" if warnings else "PASS"),
        "summary": {
            "shot_count": len(shots),
            "fps": fps,
            "total_frames": prev_end or 0,
            "total_duration_sec": round(total_video_sec, 3),
            "audio_duration_sec": audio_total_dur,
            "subject_mix": subject_mix,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def load_json_object(path: pathlib.Path, what: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"读不了 {what} `{path}`：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{what} `{path}` 的顶层必须是 JSON 对象。")
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description="分镜预检：校验 timeline.ir.json（在视频项目目录下执行）")
    ap.add_argument("ir", type=pathlib.Path, help="timeline.ir.json 路径")
    ap.add_argument("--timing", type=pathlib.Path, help="timing.json 路径，用来对照总时长和 vo_segment_id")
    ap.add_argument("--snapshot", action="store_true", help="没有 ERROR 时存一个自动快照")
    ap.add_argument("--snapshot-label", default="validated", help="自动快照标签，默认 validated")
    ap.add_argument("--snapshot-glob", action="append", default=[], help="随快照保存的源码 glob，可重复")
    ap.add_argument("--project", type=pathlib.Path, help="视频项目根目录，快照和 subject.asset 的相对路径都从这里算；默认取 timeline.ir.json 所在目录")
    ap.add_argument("--report-only", action="store_true", help="有 ERROR 也返回 0（参数或输入文件有误仍返回 2）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    try:
        ir = load_json_object(args.ir, "timeline.ir.json")
        timing = load_json_object(args.timing, "timing.json") if args.timing else None
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    project_root = args.project or args.ir.resolve().parent
    res = validate(ir, timing=timing, base_dir=project_root)

    if args.snapshot:
        if res["errors"]:
            res["snapshot"] = {"status": "NOT_SAVED", "reason": "有 ERROR，校验没通过，不存快照。"}
        else:
            script_dir = str(pathlib.Path(__file__).resolve().parent)
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            import state_snapshot  # type: ignore

            extra_files = [str(args.ir.resolve())] + ([str(args.timing.resolve())] if args.timing else [])
            try:
                sn = state_snapshot.save_snapshot(
                    project_root,
                    label=args.snapshot_label,
                    extra_files=extra_files,
                    globs=args.snapshot_glob,
                    source="validate_shots",
                )
            except ValueError as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                return 2
            sn["note"] = state_snapshot.source_note(sn)
            res["snapshot"] = sn

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sm = res["summary"]
        audio = f" | 音频 {sm['audio_duration_sec']}s" if sm["audio_duration_sec"] is not None else ""
        print(f"[{res['status']}] 镜头 {sm['shot_count']} | {sm['total_frames']} 帧 ({sm['total_duration_sec']}s @{sm['fps']}fps){audio} | ERROR={sm['error_count']} WARN={sm['warning_count']}")
        if sm["subject_mix"]:
            mix = "，".join(f"{k} {v:.0%}" for k, v in sorted(sm["subject_mix"].items(), key=lambda kv: -kv[1]))
            print(f"  画面主体时长占比：{mix}")
        for e in res["errors"]:
            print(f"  ERROR ({e['rule']}) {'[' + e['shot_id'] + '] ' if e['shot_id'] else ''}{e['msg']}")
        for w in res["warnings"]:
            print(f"  WARN  ({w['rule']}) {'[' + w['shot_id'] + '] ' if w['shot_id'] else ''}{w['msg']}")
        if "snapshot" in res:
            sn = res["snapshot"]
            print(f"  SNAPSHOT [{sn['status']}] {sn.get('snapshot_id') or sn.get('reason', '')}".rstrip())
            if sn.get("note"):
                print(f"  {sn['note']}")
    return 0 if args.report_only or not res["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
