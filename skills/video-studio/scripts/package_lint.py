#!/usr/bin/env python3
"""
video-studio 发前「标题 × 封面」检查（提速工具，只出报告，不当门禁）。

检查项：
  1. 标题字数：超过平台硬上限判失败；超过折叠线只警告，并打印折叠线内能看到的部分。
  2. 标题命中营销夸张词判失败。
  3. 标题和封面大字有没有复读：取两者的最长公共连续子串，占封面文字的比例达到 65% 就警告。
  4. 封面（可选）：竖版 3:4、横版 16:9，比例容差 0.02，短边不低于 1080 像素。PNG、JPG 都能读，需要 Pillow。

PLATFORM_LIMITS 里的字数上限和折叠线是经验值，未对照平台官方文档，发布前以平台当时的限制为准。

用法（在视频项目目录下执行）：
  python3 ~/.agents/skills/video-studio/scripts/package_lint.py --platform xiaohongshu \\
    --title "你的标题" --cover-text "封面大字" [--cover-v cover_3x4.png] [--cover-h cover_16x9.jpg] \\
    [--report-only] [--json]

退出码：0 通过或只有警告；1 字数超限、命中禁词、封面比例或像素不合规（带 --report-only 时仍返回 0）；
2 参数或封面文件有误。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

# 经验值，未对照平台官方文档
PLATFORM_LIMITS = {
    "xiaohongshu": {"hard_max": 20, "fold_at": 16},
    "douyin":      {"hard_max": 55, "fold_at": 14},
    "bilibili":    {"hard_max": 80, "fold_at": 28},
    "youtube":     {"hard_max": 100, "fold_at": 40},
}

BANNED_TITLE_WORDS = [
    "震惊", "全网疯传", "必看", "看完沉默", "颠覆认知", "细思极恐",
    "降维打击", "直接封神", "王炸", "不转不是", "太炸裂了",
]

OVERLAP_WARN = 0.65          # 最长公共连续子串占封面文字的比例
COVER_RATIO_TOL = 0.02
COVER_MIN_SHORT_SIDE = 1080  # 封面短边下限，像素
COVERS = {
    "vertical_3x4":    {"label": "竖版", "ratio": 3 / 4, "ratio_text": "3:4", "suggest": "1080×1440"},
    "horizontal_16x9": {"label": "横版", "ratio": 16 / 9, "ratio_text": "16:9", "suggest": "1920×1080"},
}


class InputError(Exception):
    """参数或封面文件有误，退出码 2。"""


def read_image(path: pathlib.Path) -> tuple[int, int, str]:
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        raise InputError("检查封面需要 Pillow：pip install pillow")
    if not path.is_file():
        raise InputError(f"找不到封面文件：{path}")
    try:
        with Image.open(path) as im:
            return im.size[0], im.size[1], str(im.format)
    except Exception as e:
        raise InputError(f"封面不是可读的图片：{path}（{type(e).__name__}）")


def strip_hashtags(s: str) -> str:
    return re.sub(r"#\S+", "", s).strip()


def norm_chars(s: str) -> str:
    return "".join(re.findall(r"[一-鿿A-Za-z0-9]", s)).lower()


def longest_common_substring(a: str, b: str) -> str:
    best_len, best_end = 0, 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best_len:
                    best_len, best_end = cur[j], i
        prev = cur
    return a[best_end - best_len:best_end]


def overlap(title: str, cover_text: str) -> tuple[float, str]:
    """返回（最长公共连续子串长度 / 封面文字长度，那段子串）。只比汉字、字母、数字，不分大小写。"""
    nt, nc = norm_chars(title), norm_chars(cover_text)
    if not nt or not nc:
        return 0.0, ""
    sub = longest_common_substring(nt, nc)
    return round(len(sub) / len(nc), 3), sub


def check_cover(key: str, path: pathlib.Path, fails: list[str]) -> dict[str, Any]:
    spec = COVERS[key]
    w, h, fmt = read_image(path)
    if abs(w / h - spec["ratio"]) > COVER_RATIO_TOL:
        fails.append(f"{spec['label']}封面 {w}×{h} 不是 {spec['ratio_text']} 比例（建议 {spec['suggest']}）。")
    if min(w, h) < COVER_MIN_SHORT_SIDE:
        fails.append(f"{spec['label']}封面 {w}×{h} 短边不足 {COVER_MIN_SHORT_SIDE} 像素（建议 {spec['suggest']}）。")
    return {"width": w, "height": h, "format": fmt}


def main() -> int:
    ap = argparse.ArgumentParser(
        description="video-studio 发前标题与封面检查。退出码 0 通过或只有警告，1 有 FAIL，2 参数或封面文件有误。",
        epilog="字数上限和折叠线是经验值，未对照平台官方文档。")
    ap.add_argument("--platform", choices=list(PLATFORM_LIMITS.keys()), required=True)
    ap.add_argument("--title", required=True, help="待发平台标题")
    ap.add_argument("--cover-text", default="", help="封面上的核心大字")
    ap.add_argument("--cover-v", type=pathlib.Path, help="可选：3:4 竖版封面（PNG 或 JPG）")
    ap.add_argument("--cover-h", type=pathlib.Path, help="可选：16:9 横版封面（PNG 或 JPG）")
    ap.add_argument("--report-only", action="store_true", help="只出报告，有 FAIL 也返回 0")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        return run(args)
    except InputError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2


def run(args: argparse.Namespace) -> int:
    lim = PLATFORM_LIMITS[args.platform]
    pure_title = strip_hashtags(args.title)
    t_len = len(pure_title)
    if t_len == 0:
        raise InputError("--title 去掉话题标签后是空的")
    fails: list[str] = []
    warns: list[str] = []

    if t_len > lim["hard_max"]:
        fails.append(f"{args.platform} 标题（去标签后 {t_len} 字）超过上限 {lim['hard_max']} 字。")

    fold_preview = pure_title[: lim["fold_at"]]
    if t_len > lim["fold_at"]:
        warns.append(f"折叠线（前 {lim['fold_at']} 字）内只显示：「{fold_preview}…」，请确认主语和悬念没被截断。")

    bad_hits = [w for w in BANNED_TITLE_WORDS if w in pure_title]
    if bad_hits:
        fails.append(f"标题命中营销夸张词：{', '.join(bad_hits)}。")

    if "——" in pure_title:
        warns.append("标题含破折号，建议换冒号、问号或空格。")

    ov, ov_text = overlap(pure_title, args.cover_text)
    if args.cover_text and ov >= OVERLAP_WARN:
        warns.append(f"标题和封面大字重合 {ov * 100:.0f}%（重合的连续文字：「{ov_text}」），封面和标题在说同一句话；"
                     "建议封面放核心画面冲突，标题补悬念或结果。")

    covers: dict[str, Any] = {}
    if args.cover_v:
        covers["vertical_3x4"] = check_cover("vertical_3x4", args.cover_v, fails)
    if args.cover_h:
        covers["horizontal_16x9"] = check_cover("horizontal_16x9", args.cover_h, fails)

    res = {
        "status": "FAIL" if fails else ("WARN" if warns else "PASS"),
        "platform": args.platform,
        "title_length": t_len,
        "fold_preview": fold_preview,
        "title_cover_overlap": ov,
        "title_cover_overlap_text": ov_text,
        "covers": covers,
        "fails": fails,
        "warns": warns,
        "notes": ["字数上限和折叠线是经验值，未对照平台官方文档"],
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"[{res['status']}] {args.platform} | {t_len}字 | 折叠预览：「{fold_preview}」 | 标题封面重合 {ov * 100:.0f}%")
        for f in fails:
            print(f"  FAIL: {f}")
        for w in warns:
            print(f"  WARN: {w}")
        print("  注：字数上限和折叠线是经验值，未对照平台官方文档。")
    return 1 if (fails and not args.report_only) else 0


if __name__ == "__main__":
    sys.exit(main())
