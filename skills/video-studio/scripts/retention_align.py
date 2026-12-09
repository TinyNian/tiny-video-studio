#!/usr/bin/env python3
"""
video-studio 发片后留存曲线 × SRT 字幕对齐脚本（提速工具，只出报告，不当门禁；零第三方依赖）。

用法（在视频项目目录下执行）：
  python3 ~/.agents/skills/video-studio/scripts/retention_align.py --retention curve.csv --srt video.srt \\
      [--ir timeline.ir.json] [--paid-note "已排除DOU+"] [--cliff-drop 5.0] [--cliff-window 3.0] [--json]

输入：
  - 留存 CSV，两列：时间 + 留存，如 `second,retention` 或 `00:05,46.5%`。没有表头也行，读不出数字的行会跳过。
    留存写成百分数（46.5 或 46.5%）或 0 到 1 的小数（0.465）都行：任何一格带 % 就按百分数；
    没有 % 且最大值不超过 1.0 时按小数处理，乘 100 后再算。
  - 标准 .srt 字幕。
  - 可选 timeline.ir.json：用 `fps` 和 `shots[].id / start_frame / end_frame` 把悬崖时刻对到镜头 id。

输出：
  - 开场留存（hook_leak）：2 秒、5 秒、15 秒留存和开场台词；
  - 悬崖（cliffs）：任意 --cliff-window 秒（默认 3 秒）的时间窗内，留存跌幅达到 --cliff-drop 个百分点（默认 5.0）。
    曲线按时间线性插值后再扫窗，所以采样间隔不同的曲线用同一把尺子；只从第 3 秒起找，开场 3 秒内的流失看开场留存。
    每处悬崖带窗口前后各 1.5 秒的字幕原文，传了 --ir 时带镜头 id；
  - 中段失血斜率（mid_slide_pct_per_min）：15 秒到 85% 片长之间每分钟掉多少个百分点。

退出码：0 正常出报告；2 参数或输入文件有误（文件不存在、留存点少于 2 个、IR 缺 fps 等）。
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import sys
from typing import Any

CLIFF_MIN_START_SEC = 3.0   # 悬崖窗口的起点不早于这个时刻
GRID_STEP_SEC = 0.25        # 扫窗步长
LINE_MARGIN_SEC = 1.5       # 悬崖窗口前后取字幕的余量


class InputError(Exception):
    """参数或输入文件有误，退出码 2。"""


def parse_timecode(s: str) -> float:
    s = s.strip()
    if re.match(r"^\d+(\.\d+)?$", s):
        return float(s)
    parts = s.replace(",", ".").split(":")
    if len(parts) == 3:
        return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return float(parts[0]) * 60 + float(parts[1])
    raise ValueError(f"无法解析时间码：{s}")


def load_srt(path: pathlib.Path) -> list[dict[str, Any]]:
    blocks = re.split(r"\n\s*\n+", path.read_text(encoding="utf-8-sig").strip())
    items = []
    for b in blocks:
        lines = [l.strip() for l in b.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        tc_line = lines[1] if "-->" in lines[1] else lines[0]
        if "-->" not in tc_line:
            continue
        a, c = [x.strip() for x in tc_line.split("-->")]
        text_lines = lines[2:] if tc_line == lines[1] else lines[1:]
        items.append({
            "start": round(parse_timecode(a), 3),
            "end": round(parse_timecode(c), 3),
            "text": " ".join(text_lines),
        })
    return items


def load_retention_csv(path: pathlib.Path) -> tuple[list[tuple[float, float]], str]:
    """返回（按时间排序的 (秒, 留存百分点) 列表, 原始写法 "percent" 或 "fraction"）。"""
    pts: list[tuple[float, float]] = []
    has_percent_sign = False
    with path.open("r", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if len(row) < 2:
                continue
            try:
                t = parse_timecode(row[0])
                raw = row[1].strip()
                if raw.endswith("%"):
                    has_percent_sign = True
                    raw = raw.rstrip("%")
                pts.append((t, float(raw)))
            except ValueError:
                continue
    pts.sort(key=lambda x: x[0])
    unit = "percent"
    if pts and not has_percent_sign and max(v for _, v in pts) <= 1.0:
        unit = "fraction"
        pts = [(t, round(v * 100.0, 4)) for t, v in pts]
    return pts, unit


def load_ir_shots(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise InputError(f"--ir 指定的文件不存在：{path}")
    try:
        ir = json.loads(path.read_text(encoding="utf-8"))
        fps = float(ir["fps"])
        raw = ir["shots"]
        if fps <= 0 or not isinstance(raw, list):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise InputError(f"--ir 读不了，或缺少 fps、shots：{path}")
    shots = []
    for i, s in enumerate(raw):
        try:
            start = float(s["start_frame"]) / fps
            end = float(s["end_frame"]) / fps if s.get("end_frame") is not None else None
            shots.append({"id": str(s.get("id", f"#{i + 1}")), "start": start, "end": end})
        except (KeyError, TypeError, ValueError):
            continue
    shots.sort(key=lambda s: s["start"])
    for i, s in enumerate(shots):  # 没写 end_frame 的镜头，到下一镜头开始为止
        if s["end"] is None:
            s["end"] = shots[i + 1]["start"] if i + 1 < len(shots) else float("inf")
    if not shots:
        raise InputError(f"--ir 里没有可用的镜头（需要 start_frame）：{path}")
    return shots


def shot_at(shots: list[dict[str, Any]], t: float) -> str | None:
    for s in shots:
        if s["start"] <= t < s["end"]:
            return s["id"]
    return None


def shots_between(shots: list[dict[str, Any]], a: float, b: float) -> list[str]:
    return [s["id"] for s in shots if s["start"] < b and s["end"] > a]


def lines_between(srt: list[dict[str, Any]], a: float, b: float) -> list[str]:
    return [
        f"[{x['start']:.1f}s-{x['end']:.1f}s] {x['text']}"
        for x in srt
        if x["end"] >= a and x["start"] <= b
    ]


def interp_at(pts: list[tuple[float, float]], target_s: float) -> float | None:
    if not pts:
        return None
    for i in range(len(pts)):
        if pts[i][0] >= target_s:
            if i == 0:
                return round(pts[0][1], 2)
            t0, v0 = pts[i - 1]
            t1, v1 = pts[i]
            if t1 == t0:
                return round(v1, 2)
            ratio = (target_s - t0) / (t1 - t0)
            return round(v0 + (v1 - v0) * ratio, 2)
    return round(pts[-1][1], 2)


def _val(pts: list[tuple[float, float]], t: float) -> float:
    """不取整的插值，用于扫窗。"""
    for i in range(len(pts)):
        if pts[i][0] >= t:
            if i == 0:
                return pts[0][1]
            t0, v0 = pts[i - 1]
            t1, v1 = pts[i]
            return v1 if t1 == t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return pts[-1][1]


def find_cliffs(pts: list[tuple[float, float]], window: float, min_drop: float) -> list[dict[str, Any]]:
    """扫描每个起点 t 的 [t, t+window]，跌幅 >= min_drop 的连续起点合成一处悬崖，取跌幅最大的窗口，
    再把区间收窄到曲线实际在掉的那一段。"""
    end_t = pts[-1][0]
    n = int((end_t - window - CLIFF_MIN_START_SEC) / GRID_STEP_SEC + 1e-9) + 1
    if n <= 0:
        return []
    grid = [CLIFF_MIN_START_SEC + i * GRID_STEP_SEC for i in range(n)]
    drops = [_val(pts, t) - _val(pts, t + window) for t in grid]

    events: list[list[int]] = []
    for i, d in enumerate(drops):
        if d >= min_drop - 1e-9:
            if events and events[-1][-1] == i - 1:
                events[-1].append(i)
            else:
                events.append([i])

    cliffs = []
    fine_step = GRID_STEP_SEC / 5
    for ev in events:
        a, b = grid[ev[0]], grid[ev[-1]] + window       # 这一处悬崖涉及的全部窗口
        lo, hi = _val(pts, a), _val(pts, b)
        d = lo - hi
        fine = [a + k * fine_step for k in range(int((b - a) / fine_step) + 1)]
        # 收窄到曲线真正在掉的那一段：离开起点 5% 跌幅，到接近终点 5% 跌幅
        a2 = max((t for t in fine if _val(pts, t) >= lo - 0.05 * d), default=a)
        b2 = min((t for t in fine if t >= a2 and _val(pts, t) <= hi + 0.05 * d), default=b)
        cliffs.append({
            "from_sec": round(a2, 2),
            "to_sec": round(b2, 2),
            "at_sec": round((a2 + b2) / 2, 2),
            "drop_pct": round(_val(pts, a2) - _val(pts, b2), 2),
            "max_window_drop_pct": round(max(drops[i] for i in ev), 2),
            "from_ret": round(_val(pts, a2), 2),
            "to_ret": round(_val(pts, b2), 2),
            "window": [round(a, 2), round(b, 2)],
        })
    return cliffs


def main() -> int:
    ap = argparse.ArgumentParser(description="video-studio 留存曲线与 SRT 字幕对齐（提速工具，只出报告）。退出码 0 正常，2 输入有误。")
    ap.add_argument("--retention", type=pathlib.Path, required=True, help="留存曲线 CSV")
    ap.add_argument("--srt", type=pathlib.Path, required=True, help="成片 SRT 字幕")
    ap.add_argument("--ir", type=pathlib.Path, help="可选：timeline.ir.json，把悬崖时刻对到镜头 id")
    ap.add_argument("--cliff-drop", type=float, default=5.0, help="悬崖阈值：时间窗内的跌幅，单位百分点（默认 5.0）")
    ap.add_argument("--cliff-window", type=float, default=3.0, help="悬崖时间窗，单位秒（默认 3.0）")
    ap.add_argument("--paid-note", default="未声明（请先核对是否含 DOU+/薯条投流再归因）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        return run(args)
    except InputError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2


def run(args: argparse.Namespace) -> int:
    for p, name in ((args.retention, "--retention"), (args.srt, "--srt")):
        if not p.is_file():
            raise InputError(f"{name} 指定的文件不存在：{p}")
    if args.cliff_window <= 0:
        raise InputError("--cliff-window 必须大于 0")
    shots = load_ir_shots(args.ir) if args.ir else None

    try:
        pts, unit = load_retention_csv(args.retention)
        srt = load_srt(args.srt)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise InputError(f"输入文件读不了：{e}")
    if len(pts) < 2:
        raise InputError("留存数据不足 2 个时间点")

    r2 = interp_at(pts, 2.0)
    r5 = interp_at(pts, 5.0)
    r15 = interp_at(pts, 15.0)
    end_t, end_r = pts[-1]

    cliffs = find_cliffs(pts, args.cliff_window, args.cliff_drop)
    for c in cliffs:
        c["nearby_lines"] = lines_between(srt, c["window"][0] - LINE_MARGIN_SEC, c["window"][1] + LINE_MARGIN_SEC)
        if shots is not None:
            c["shot_at_sec"] = shot_at(shots, c["at_sec"])
            c["shots_in_window"] = shots_between(shots, c["from_sec"], c["to_sec"])

    # 中段斜率（从 15s 到 85% 时长）
    mid_start = min(15.0, end_t * 0.2)
    mid_end = end_t * 0.85
    vm0, vm1 = interp_at(pts, mid_start), interp_at(pts, mid_end)
    slide_per_min = None
    if vm0 is not None and vm1 is not None and mid_end > mid_start:
        slide_per_min = round((vm0 - vm1) / ((mid_end - mid_start) / 60.0), 2)

    res = {
        "confounder_check": args.paid_note,
        "retention_unit": unit,
        "cliff_rule": {"window_sec": args.cliff_window, "min_drop_pct": args.cliff_drop, "search_from_sec": CLIFF_MIN_START_SEC},
        "hook_leak": {
            "ret_at_2s": r2,
            "bounce_2s_est": round(100.0 - r2, 2) if r2 is not None else None,
            "ret_at_5s": r5,
            "ret_at_15s": r15,
            "opening_lines": lines_between(srt, 0.0, 5.0),
        },
        "cliffs": cliffs,
        "mid_slide_pct_per_min": slide_per_min,
        "final_retention": {"at_sec": end_t, "ret_pct": end_r},
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"投流核查：{args.paid_note}")
        if unit == "fraction":
            print("留存按 0 到 1 的小数读入，已乘 100。")
        print(f"开场留存：2s={r2}% (2s跳出≈{res['hook_leak']['bounce_2s_est']}%) | 5s={r5}% | 15s={r15}% | 结尾({end_t:.0f}s)={end_r}%")
        print(f"中段失血斜率：{slide_per_min}% / 分钟")
        print(f"悬崖（{args.cliff_window:g} 秒内跌幅 >= {args.cliff_drop:g} 个百分点）：{len(cliffs)} 处")
        for c in cliffs:
            where = ""
            if shots is not None:
                others = [s for s in c["shots_in_window"] if s != c["shot_at_sec"]]
                where = f" | 镜头 {c['shot_at_sec'] or '不在 IR 范围内'}" + (f"（窗内还有 {', '.join(others)}）" if others else "")
            print(f"  - {c['from_sec']}s → {c['to_sec']}s 跌 {c['drop_pct']} 个百分点 ({c['from_ret']}%→{c['to_ret']}%，"
                  f"最陡 {args.cliff_window:g} 秒内掉 {c['max_window_drop_pct']}){where}")
            for ln in c["nearby_lines"]:
                print(f"      {ln}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
