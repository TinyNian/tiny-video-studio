#!/usr/bin/env python3
"""
video-studio 渲染前视觉与动效去 AI 味静态自检脚本（零第三方依赖，提速诊断工具）。

定位（遵守 State over Action 与项目风格最高定义权）：
  - 仅在渲染前提前暴露工程确定性坑（如 Math.random、无 seed 噪点、Remotion 里的 CSS transition）
    与高频 AI 模板套路（无参默认 spring 橡皮筋过冲、装饰色条、紫蓝霓虹发光、毛玻璃卡片、阅读期漂浮）。
  - 审美提醒永远只记 WARN，不阻断项目独立视觉风格；默认退出码恒为 0。
  - 仅当显式传入 --strict-engineering 时，工程确定性错误（ENG）才返回 1（带 --report-only 仍返 0）。

用法（在视频项目目录下执行）：
  python3 ~/.agents/skills/video-studio/scripts/visual_deai_lint.py <源码文件或目录> \\
      [--spec SPEC.md] [--strict-engineering] [--report-only] [--json]

放行写法：在项目 SPEC.md 中写 `allow: <rule_id>`（如 `allow: glassmorphism_card`）即可跳过该条提醒。
退出码：0 正常（或无阻断项）；1 仅在 --strict-engineering 且有 ENG 错误时返回；2 参数或路径有误。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any


SCAN_EXTS = {".tsx", ".ts", ".jsx", ".js", ".html", ".css", ".scss"}
IGNORED_DIRS = {
    ".git",
    ".video-studio",
    "node_modules",
    "dist",
    "build",
    "out",
    "qa_out",
    "vendor",
    "__pycache__",
    ".next",
    ".cache",
}

RE_MATH_RANDOM = re.compile(r"\bMath\.random\s*\(")
RE_FE_TURBULENCE = re.compile(r"<feTurbulence\b[^>]*>", re.IGNORECASE | re.DOTALL)
RE_CSS_TRANSITION = re.compile(r"(?:^|[\s;{])transition\s*:|transitionProperty|\banimate-(?:pulse|bounce|spin|ping|fade)\b")
RE_DEFAULT_SPRING = re.compile(r"\bspring\s*\(\s*\{([^{}]*)\}\s*\)", re.DOTALL)
RE_IDLE_SIN = re.compile(r"Math\.sin\s*\([^)]*\)\s*\*\s*\d+")
RE_ACCENT_STRIP = re.compile(
    r"(?:border-left|borderLeft|border-top|borderTop)\s*[:=]\s*['\"`]?[3-9]px\s+solid\s+(?:#[0-9a-fA-F]{3,8}|rgba?\(|hsl)",
    re.IGNORECASE,
)
RE_AI_PURPLE_HEX = re.compile(r"#(?:7c3aed|8b5cf6|6366f1|a78bfa|00f0ff|00e5ff)\b", re.IGNORECASE)
RE_GLOW_PROP = re.compile(r"(?:shadowBlur\s*[:=]\s*[1-9]\d*|box-shadow\s*:[^;\n]*(?:rgba|#[0-9a-fA-F]{3,8}))", re.IGNORECASE)
RE_GLASS = re.compile(r"backdrop-?filter\s*[:=][^;\n]*blur\s*\(", re.IGNORECASE)
RE_LONG_SVG_PATH = re.compile(r"<path\b[^>]*\bd\s*=\s*['\"]([^'\"]{600,})['\"]", re.IGNORECASE)
# 伪极简直角白底卡片框（去掉圆角但依然是白底 + 边框 + 大内边距的 PPT 卡片，兼容模板字符串 ${...}）
RE_STYLE_OBJ = re.compile(r"style\s*=\s*\{\{(?:[^{}]|\$\{[^{}]*\})*\}\}", re.DOTALL)
RE_WHITE_BG = re.compile(r"(?:backgroundColor|background)\s*:\s*['\"`]#(?:fff|ffffff|fefefe|fcfcfc)['\"`]", re.IGNORECASE)
# 极微幅缓慢缩放（1%–4% 缩放常被用来骗过 freezedetect）
RE_MICRO_SCALE = re.compile(
    r"scale\s*\(\s*\$\{\s*1\s*\+\s*[^}]*\*\s*0\.0[1-4]\d*\s*\}\s*\)",
    re.IGNORECASE,
)


def parse_spec_allows(spec_path: pathlib.Path | None) -> set[str]:
    if not spec_path or not spec_path.is_file():
        return set()
    allows: set[str] = set()
    text = spec_path.read_text(encoding="utf-8", errors="ignore")
    for m in re.finditer(r"(?i)^\s*[-*]?\s*allow\s*:\s*([a-z0-9_,\s-]+)$", text, re.MULTILINE):
        for item in re.split(r"[,\s]+", m.group(1).strip()):
            if item:
                allows.add(item.lower())
    return allows


def collect_files(target: pathlib.Path) -> list[pathlib.Path]:
    if target.is_file():
        return [target]
    files: list[pathlib.Path] = []
    for p in sorted(target.rglob("*")):
        if not p.is_file():
            continue
        if any(part in IGNORED_DIRS for part in p.relative_to(target).parts[:-1]):
            continue
        if p.suffix.lower() in SCAN_EXTS:
            files.append(p)
    return files


def _line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _snippet(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:140]
    return ""


def scan_file(path: pathlib.Path, base: pathlib.Path, allows: set[str]) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    lines = text.splitlines()
    rel = str(path.relative_to(base)) if path != base else path.name
    is_remotion = path.suffix.lower() in {".tsx", ".jsx", ".ts", ".js"} and (
        "remotion" in text or "useCurrentFrame" in text
    )
    findings: list[dict[str, Any]] = []

    def add(severity: str, rule: str, lineno: int, msg: str, fix: str) -> None:
        if rule.lower() in allows:
            return
        findings.append({
            "severity": severity,
            "rule": rule,
            "file": rel,
            "line": lineno,
            "snippet": _snippet(lines, lineno),
            "msg": msg,
            "fix": fix,
        })

    # 1. ENG: Math.random() 破坏逐帧确定性
    for m in RE_MATH_RANDOM.finditer(text):
        add(
            "ENG",
            "non_deterministic_random",
            _line_no(text, m.start()),
            "检测到 Math.random()，会导致视频逐帧渲染不可复现或随机闪烁。",
            "改用固定种子 PRNG（如 mulberry32）或 @remotion/noise。",
        )

    # 2. ENG: 无固定 seed 的 feTurbulence
    for m in RE_FE_TURBULENCE.finditer(text):
        tag = m.group(0)
        if not re.search(r"\bseed\s*=", tag, re.IGNORECASE):
            add(
                "ENG",
                "unseeded_turbulence",
                _line_no(text, m.start()),
                "<feTurbulence> 未显式指定 seed，渲染时噪点可能漂移或不一致。",
                "补充固定 seed（或按 12fps 阶梯切换确定性 seed 列表）。",
            )

    # 3. ENG: Remotion 组件里混用 CSS transition / Tailwind animate-*
    if is_remotion:
        for m in RE_CSS_TRANSITION.finditer(text):
            add(
                "ENG",
                "css_transition_in_remotion",
                _line_no(text, m.start()),
                "Remotion 组件中出现 CSS transition 或 Tailwind animate-*，与逐帧渲染时钟脱节。",
                "改由 useCurrentFrame() + interpolate() 或校准后的 spring() 驱动。",
            )

    # 4. MOTION_WARN: Remotion spring() 未传 config（默认 damping:10 阻尼比 0.50，16.3% 过冲）
    for m in RE_DEFAULT_SPRING.finditer(text):
        body = m.group(1)
        if not re.search(r"\bconfig\s*:", body):
            add(
                "MOTION_WARN",
                "default_spring_no_config",
                _line_no(text, m.start()),
                "spring() 未传 config，默认阻尼比仅 0.50（理论过冲 16.3%），易显橡皮筋果冻感。",
                "按角色显式传 config：主力 {mass:1,stiffness:380,damping:31}，镜头/透明 {mass:1,stiffness:200,damping:29}。",
            )

    # 5. MOTION_WARN: 疑似阅读期无动机 Math.sin 持续漂浮
    for m in RE_IDLE_SIN.finditer(text):
        ln = _line_no(text, m.start())
        ctx_line = _snippet(lines, ln).lower()
        if any(k in ctx_line for k in ("wobble", "float", "yoff", "translate", "offset", "breath", "bob")):
            add(
                "MOTION_WARN",
                "idle_sin_wobble",
                ln,
                "检测到疑似持续正弦漂浮（Math.sin 驱动位移），阅读期晃动容易显廉价 AI 味。",
                "确认是否为真实物理周期运动；若只是待机装饰晃动，建议删除并留静止呼吸。",
            )

    # 6. VISUAL_WARN: 左侧/顶部纯色装饰条
    for m in RE_ACCENT_STRIP.finditer(text):
        add(
            "VISUAL_WARN",
            "decorative_accent_strip",
            _line_no(text, m.start()),
            "检测到 3px+ 彩色左侧/顶部装饰边条，是典型 AI 默认卡片套路。",
            "改用留白、字号反差、细全框发丝线或克制语义色点承载层级；如系本项目刻意风格，可在 SPEC.md 写 allow: decorative_accent_strip。",
        )

    # 7. VISUAL_WARN: 高频紫蓝霓虹配发光阴影
    purple_hits = list(RE_AI_PURPLE_HEX.finditer(text))
    glow_hits = list(RE_GLOW_PROP.finditer(text))
    if purple_hits and glow_hits:
        add(
            "VISUAL_WARN",
            "ai_purple_blue_glow",
            _line_no(text, purple_hits[0].start()),
            f"同文件同时出现高频紫蓝/荧光青色值（{len(purple_hits)} 处）与发光阴影（{len(glow_hits)} 处），易显默认 AI 科技大屏味。",
            "改用项目 SPEC.md 锁定的克制色板与明度差分层；如系复古/霓虹题材刻意设计，可在 SPEC.md 写 allow: ai_purple_blue_glow。",
        )

    # 8. VISUAL_WARN: 毛玻璃卡片套路
    for m in RE_GLASS.finditer(text):
        add(
            "VISUAL_WARN",
            "glassmorphism_card",
            _line_no(text, m.start()),
            "检测到 backdrop-filter blur 毛玻璃样式，在科普/讲解视频中易落入 SaaS 卡片模板。",
            "优先采用无框画卷或 4%–6% 明度差实底；如系 UI 产品演示确需玻璃态，在 SPEC.md 写 allow: glassmorphism_card。",
        )

    # 9. VISUAL_WARN: 超长裸写内联 SVG path
    for m in RE_LONG_SVG_PATH.finditer(text):
        add(
            "VISUAL_WARN",
            "inline_hand_coded_svg_blob",
            _line_no(text, m.start()),
            f"检测到超长裸写 <path d=...>（{len(m.group(1))} 字符），需确认是否为粗糙手搓占位图。",
            "常规图标改用 Phosphor/Lucide，复杂数据图用真实函数或 visx，精致手绘用独立资产文件或 Rough.js/p5.brush。",
        )

    # 10. VISUAL_WARN: 批量直角纯白边框文字卡（去掉圆角但本质仍是 PPT 卡片）
    white_card_hits: list[int] = []
    for m in RE_STYLE_OBJ.finditer(text):
        blk = m.group(0)
        if RE_WHITE_BG.search(blk) and re.search(r"\bborder\s*:", blk) and re.search(r"\bpadding\s*:", blk):
            white_card_hits.append(_line_no(text, m.start()))
    if len(white_card_hits) >= 3:
        add(
            "VISUAL_WARN",
            "static_ppt_card_box",
            white_card_hits[0],
            f"同文件出现 {len(white_card_hits)} 处纯白实底加边框的大内边距容器，疑似把圆角塑料卡换成了直角白框 PPT 卡片。",
            "改用无框画卷、真实界面录屏、结构示意图或空间运镜承载信息；如确系产品 UI 窗口演示，可在 SPEC.md 写 allow: static_ppt_card_box。",
        )

    # 11. MOTION_WARN: 1%–4% 极微幅缓慢缩放（常用于绕过 3s 静帧检查但无真实动效节奏）
    for m in RE_MICRO_SCALE.finditer(text):
        add(
            "MOTION_WARN",
            "micro_scale_freeze_bypass",
            _line_no(text, m.start()),
            "检测到 1%–4% 极微幅持续缩放（scale(1 + ... * 0.0x)），易沦为应付静帧检查的伪动效。",
            "改用 Cue 驱动的局部聚焦、状态切换、步骤推进或空间镜头调度；如系刻意电影慢推，可在 SPEC.md 写 allow: micro_scale_freeze_bypass。",
        )

    return findings


def main() -> int:
    ap = argparse.ArgumentParser(
        description="video-studio 渲染前视觉与动效去 AI 味静态自检（默认仅诊断返回 0，不限制独立风格）。"
    )
    ap.add_argument("target", type=pathlib.Path, help="待扫描的视频源码文件或目录")
    ap.add_argument("--spec", type=pathlib.Path, help="可选项目 SPEC.md 路径（读取 allow: 放行规则）")
    ap.add_argument("--strict-engineering", action="store_true", help="存在 ENG 确定性渲染错误时返回退出码 1")
    ap.add_argument("--report-only", action="store_true", help="恒返回 0")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args()

    if not args.target.exists():
        print(f"错误：找不到路径 {args.target}", file=sys.stderr)
        return 2
    if args.spec and not args.spec.is_file():
        print(f"错误：找不到 --spec 指定的文件 {args.spec}", file=sys.stderr)
        return 2

    allows = parse_spec_allows(args.spec)
    files = collect_files(args.target)
    all_findings: list[dict[str, Any]] = []
    for f in files:
        all_findings.extend(scan_file(f, args.target, allows))

    eng_cnt = sum(1 for x in all_findings if x["severity"] == "ENG")
    motion_cnt = sum(1 for x in all_findings if x["severity"] == "MOTION_WARN")
    visual_cnt = sum(1 for x in all_findings if x["severity"] == "VISUAL_WARN")
    status = "FAIL" if (args.strict_engineering and eng_cnt > 0) else ("WARN" if all_findings else "PASS")

    report = {
        "status": status,
        "target": str(args.target),
        "files_scanned": len(files),
        "spec_allows": sorted(allows),
        "counts": {"ENG": eng_cnt, "MOTION_WARN": motion_cnt, "VISUAL_WARN": visual_cnt},
        "findings": all_findings,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"[{status}] 扫描 {len(files)} 个文件 | ENG={eng_cnt} MOTION_WARN={motion_cnt} VISUAL_WARN={visual_cnt}"
        )
        for item in all_findings:
            print(f"  [{item['severity']}] {item['file']}:{item['line']} ({item['rule']})")
            print(f"    问题：{item['msg']}")
            print(f"    建议：{item['fix']}")
            if item["snippet"]:
                print(f"    代码：{item['snippet']}")

    if args.report_only:
        return 0
    return 1 if (args.strict_engineering and eng_cnt > 0) else 0


if __name__ == "__main__":
    sys.exit(main())
