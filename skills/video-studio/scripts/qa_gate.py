#!/usr/bin/env python3
"""
video-studio 成片质检脚本：数值硬检查 + 审片证据图。

依赖：Python 标准库、ffmpeg/ffprobe；装了 Pillow 时证据图带时间码，装了 ffmpeg-skill 时多一路内容检查。

做什么：
  1. 数值检查：时长、分辨率、帧率、像素格式、音画时长偏差、ebur128 综合响度和真峰值。
  2. 内容缺陷扫描：内建扫描每次都跑（黑场、静帧、静音，带起止时间；另外逐帧取亮度，找连续 1 到 3 帧的亮度突变，
     只记警告，不判失败）；
     找到 ffmpeg-skill 时再跑它的 `check.py --content --json`，
     black、frozen、silence、dropouts、flashes、first frame 任一行不是 PASS 就记失败。两路取并集。
  3. 先把 qa_report.json 写进 --out-dir（这时 status 是 INCOMPLETE，数值已有失败项则是 FAIL），再出证据图，
     出完才把 status 改成 PASS 或 FAIL。联系表或开场条没生成记一条 FAIL；其余证据图失败只记警告。
  4. 证据图：
     contact-sheet.jpg      联系表，约每 10 秒一帧（最少 12 帧，最多 48 帧），带时间码；
     opening-strip.jpg      开场 0 到 1 秒的 6 帧条；
     cut-strips/*.jpg       每个切点前 3 帧加后 3 帧的连续帧条，下面接同一时间窗的音频波形，
                            切点超过 24 个时均匀抽 24 个，跳过的写进报告；
     flash-strips/*.jpg     每处亮度突变的前 3 帧加后 3 帧，标 FLASH；最多 8 张，跳过的写进报告；
     rhythm-barcode.jpg     全片三轨总览图：上轨 Movie Barcode 色带（查色偏/串色）、中轨帧间运动强度曲线
                            （查“前冲后死”或微缩放伪动效）、下轨时间刻度与切点标尺；
                            片长 >= 15s 且同时满足 calm_ratio >= 0.90 与 motion_l1_avg < 0.80 时判 FAIL
                            （防靠 2% 缓慢缩放+进度条绕过静帧检测，刻意静画风格可用 --allow-high-calm 放行）；
     motion-strips/*.jpg    抽样镜头的镜内 0.25s 等间隔 6 帧动效轨迹条（最多 6 张），供审片人看单镜动效质感；
     mobile-safe-360px-<platform>.jpg  只对竖屏成片出：360px 宽的 4 帧加平台界面遮挡红框（经验值，未对照平台文档）；
     mobile-360px.jpg       横屏成片出同样 4 帧，不画红框。

用法（在视频项目目录下执行）：
  python3 ~/.agents/skills/video-studio/scripts/qa_gate.py final.mp4 --out-dir ./qa_out \\
      [--ir timeline.ir.json] [--cuts 3.5,12.2] [--platform douyin|xiaohongshu|shorts|bilibili] \\
      [--target-lufs -18.0] [--lufs-tol 1.0] [--allow-high-calm] [--report-only] [--json]

ffmpeg-skill 位置：依次找环境变量 FFMPEG_SKILL_DIR、~/.agents/skills/ffmpeg-skill，
都没有就只用内建扫描，并在报告里写明哪些检查没做。

退出码：0 通过；1 有 FAIL（带 --report-only 时仍返回 0）；2 参数或输入文件有误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from typing import Any

# ---------------------------------------------------------------------------
# 阈值
# ---------------------------------------------------------------------------
LUFS_TARGET = -18.0       # 默认综合响度目标，按交付规格调整
LUFS_TOL = 1.0
TRUE_PEAK_MAX_DBTP = -1.0  # 真峰值高于此值判失败，量不到也判失败
AV_DRIFT_MAX_SEC = 0.15    # 音视频流时长偏差上限

# 黑场、静帧和静音的默认检查阈值，单位为秒。
BLACK_FAIL_SEC = 1.0       # 黑场达到这个时长判失败，更短的只记警告
BLACK_DETECT_SEC = 0.1
FREEZE_FAIL_SEC = 3.0      # 静帧达到这个时长判失败
FREEZE_DETECT_SEC = 2.0
SILENCE_NOISE_DB = -50
SILENCE_FAIL_SEC = 2.0     # 静音超过这个时长判失败
SILENCE_DETECT_SEC = 1.0

# 高静止伪动效拦截阈值（针对靠 2%–3% 缓慢缩放 + 进度条绕过 freezedetect 的 PPT 化成片）
HIGH_CALM_MIN_DUR_SEC = 15.0
CALM_RATIO_WARN = 0.85
CALM_RATIO_FAIL = 0.90
MOTION_L1_AVG_FAIL = 0.80

# 亮度突变（闪帧）：缩到 160 宽后逐帧取亮度均值（0 到 255）。某一帧比前一帧跳变不小于 LUMA_JUMP，
# 并且在 LUMA_MAX_FRAMES 帧之内回到跳变前那一帧的 ±LUMA_RETURN 以内，记一处。三个值是经验值，没有出处。
# 短时亮度跳变仅提示复核，保留有意闪切。
LUMA_JUMP = 40.0
LUMA_RETURN = 15.0
LUMA_MAX_FRAMES = 3
FLASH_STRIP_MAX = 8

# 上游 check.py 的 --content 输出里，这些行不是 PASS 就记失败
UPSTREAM_ROWS = ("black", "frozen", "silence", "dropouts", "flashes", "first frame")
UPSTREAM_TIMEOUT_SEC = 900

# 证据图
CONTACT_SECONDS_PER_FRAME = 10.0
CONTACT_MIN_FRAMES, CONTACT_MAX_FRAMES = 12, 48
CONTACT_FRAME_WIDTH = 480
CUT_FRAMES_EACH_SIDE = 3
CUT_STRIP_MAX = 24
CUT_FRAME_WIDTH = 240
OPENING_FRAME_WIDTH = 320
MOTION_STRIP_MAX = 6
MOTION_STRIP_FRAMES = 6
MOTION_STRIP_STEP_SEC = 0.25
MOTION_FRAME_WIDTH = 300
BARCODE_MAX_SAMPLES = 720

# 竖屏界面遮挡区比例 (top, bottom, left, right)。经验值，未对照平台文档。
PLATFORM_SAFE_ZONES = {
    "douyin":      (0.08, 0.15, 0.04, 0.14),
    "xiaohongshu": (0.10, 0.14, 0.04, 0.12),
    "shorts":      (0.08, 0.12, 0.04, 0.14),
    "bilibili":    (0.06, 0.10, 0.04, 0.04),
}

PIX_FMT_OK = {"yuv420p"}
PIX_FMT_WARN = {"yuvj420p"}  # 全范围的 8 位 4:2:0，ffprobe 对 yuv420p + full range 的叫法；记警告，不判失败

class InputError(Exception):
    """参数或输入文件有误，退出码 2。"""

# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def fmt_span(a: float, b: float) -> str:
    return f"{a:.2f}-{b:.2f}s"

def probe_media(path: pathlib.Path) -> dict[str, Any]:
    try:
        p = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, check=True,
        )
        data = json.loads(p.stdout)
    except FileNotFoundError:
        raise InputError("找不到 ffprobe，请先装 FFmpeg")
    except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
        detail = getattr(e, "stderr", "") or str(e)
        raise InputError(f"ffprobe 读不了 {path}：{detail.strip()[:200]}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})

    def dur(stream: dict | None) -> float:
        if not stream:
            return 0.0
        try:
            return float(stream.get("duration", fmt.get("duration", 0)))
        except (TypeError, ValueError):
            return 0.0

    def start(stream):
        try:
            t = float(stream["start_time"])
        except (KeyError, TypeError, ValueError):
            return None
        return t if math.isfinite(t) else None

    v_dur, a_dur = dur(v), dur(a)
    fps = 0.0
    if v:
        try:
            num, den = str(v.get("r_frame_rate", "0/1")).split("/")
            fps = round(float(num) / float(den), 3) if float(den) else 0.0
        except (ValueError, ZeroDivisionError):
            fps = 0.0
    container = float(fmt.get("duration", 0) or 0)
    return {
        "duration_sec": round(container, 3),
        "video_start_sec": start(v),
        "audio_start_sec": start(a),
        "video_duration_sec": round(v_dur, 3),
        "audio_duration_sec": round(a_dur, 3),
        "av_drift_sec": round(abs(v_dur - a_dur), 3) if (v and a) else None,
        "width": int(v["width"]) if v else 0,
        "height": int(v["height"]) if v else 0,
        "fps": fps,
        "pix_fmt": v.get("pix_fmt") if v else None,
        "color_range": v.get("color_range") if v else None,
        "has_audio": a is not None,
        "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
    }

def stream_offset_warning(media):
    """流的起点与流长度是两回事。只提示可见的时间轴错位，不能据此推断声画内容是否同步。"""
    video, audio = media.get("video_start_sec"), media.get("audio_start_sec")
    fps = media["fps"]
    if video is None or audio is None or fps <= 0:
        return None
    delay = audio - video
    if abs(delay) * fps < 1:
        return None
    return (f"音频流比视频流{'晚' if delay > 0 else '早'}开始 {abs(delay):.3f}s（约 {abs(delay)*fps:.1f} 帧）。"
            "核对导出起点和实际发音，刻意错开时保留原安排。")

def measure_audio_ebur128(path: pathlib.Path) -> dict[str, Any]:
    res = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vn",
         "-filter_complex", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    m_i = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", res.stderr)
    m_tp = re.findall(r"Peak:\s*(-?[\d.]+|-?inf)\s*dBFS", res.stderr)
    try:
        peak = float(m_tp[-1]) if m_tp else None
    except ValueError:
        peak = None
    return {
        "integrated_lufs": float(m_i[-1]) if m_i else None,
        "true_peak_dbtp": peak,
    }

# ---------------------------------------------------------------------------
# 内容缺陷：内建扫描 + 上游 check.py
# ---------------------------------------------------------------------------
def detect_luma_spikes(samples: list[tuple[float, float]], fps: float) -> list[dict[str, Any]]:
    """samples 是逐帧的 (秒, 亮度均值)。某帧比前一帧跳变 >= LUMA_JUMP，且 LUMA_MAX_FRAMES 帧之内
    回到跳变前那一帧的 ±LUMA_RETURN 以内，记为一处，frames 是偏离的连续帧数。"""
    spikes: list[dict[str, Any]] = []
    n = len(samples)
    i = 1
    while i < n:
        base = samples[i - 1][1]
        if abs(samples[i][1] - base) < LUMA_JUMP:
            i += 1
            continue
        for length in range(1, LUMA_MAX_FRAMES + 1):
            j = i + length
            if j < n and abs(samples[j][1] - base) <= LUMA_RETURN:
                peak = max((samples[k][1] for k in range(i, j)), key=lambda y: abs(y - base))
                t = samples[i][0]
                spikes.append({
                    "t": round(t, 3),
                    "frame": round(t * fps) if fps else i,
                    "frames": length,
                    "from_luma": round(base, 1),
                    "peak_luma": round(peak, 1),
                    "delta": round(peak - base, 1),
                })
                i = j
                break
        else:
            i += 1
    return spikes

def frame_clock(samples, fps):
    """比较显示顺序与时间戳。片头的整体平移另查音画起点。"""
    if not samples or not fps or fps <= 0:
        return None
    origin = samples[0][0]
    first = None
    worst = 0
    peak = 0.
    for i, (pts, _) in enumerate(samples):
        offset = (pts-origin) * fps - i
        if abs(offset) > abs(peak):
            worst, peak = i, offset
        if first is None and abs(offset) > .5 + fps * 1e-6:
            first = i
    return {"fps": fps, "first_mismatch": first, "peak_frame": worst,
            "peak_offset_frames": round(peak, 4)}

def builtin_scan(path: pathlib.Path, has_audio: bool, total_dur: float, fps: float,
                 timeline_fps=None) -> dict[str, Any]:
    """一次解码扫描黑场、静帧、静音和亮度突变，返回带时间的段。"""
    vf = (f"blackdetect=d={BLACK_DETECT_SEC}:pix_th=0.10,freezedetect=n=-60dB:d={FREEZE_DETECT_SEC},"
          "scale=160:-2,signalstats,settb=AVTB,metadata=print:key=lavfi.signalstats.YAVG:file=-")
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vf", vf]
    if has_audio:
        cmd += ["-af", f"silencedetect=n={SILENCE_NOISE_DB}dB:d={SILENCE_DETECT_SEC}"]
    cmd += ["-f", "null", "-"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    err = p.stderr
    number = r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    # 统一到微秒时基。长片的 pts_time 仅保留有限有效位，不能用它判断是否差半帧。
    luma = [(int(pts) / 1_000_000, float(y)) for pts, y in re.findall(
        rf"\bpts:\s*(-?\d+)\s+pts_time:\s*\S+\s*\n\s*lavfi\.signalstats\.YAVG={number}", p.stdout)]

    black = [
        {"start": float(a), "end": float(b), "duration": float(c)}
        for a, b, c in re.findall(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", err)
    ]

    f_start = [float(x) for x in re.findall(r"freeze_start:\s*([\d.]+)", err)]
    f_dur = [float(x) for x in re.findall(r"freeze_duration:\s*([\d.]+)", err)]
    f_end = [float(x) for x in re.findall(r"freeze_end:\s*([\d.]+)", err)]
    frozen = []
    for i, s in enumerate(f_start):
        d = f_dur[i] if i < len(f_dur) else max(0.0, total_dur - s)
        e = f_end[i] if i < len(f_end) else s + d
        frozen.append({"start": s, "end": e, "duration": d})

    s_start = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", err)]
    s_end = re.findall(r"silence_end:\s*(-?[\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", err)
    silence = []
    for i, s in enumerate(s_start):
        if i < len(s_end):
            e, d = float(s_end[i][0]), float(s_end[i][1])
        else:  # 静音一直到片尾，ffmpeg 没来得及写 silence_end
            e = total_dur
            d = max(0.0, total_dur - s)
        silence.append({"start": max(0.0, s), "end": e, "duration": d})

    return {"black": black, "frozen": frozen, "silence": silence,
            "frame_clock": frame_clock(luma, timeline_fps or fps),
            "luma_frames_read": len(luma), "luma_spikes": detect_luma_spikes(luma, fps),
            "ffmpeg_returncode": p.returncode,
            "ffmpeg_stderr_tail": err.strip().splitlines()[-1][:200] if p.returncode != 0 and err.strip() else None}

def find_ffmpeg_skill() -> tuple[pathlib.Path | None, list[str]]:
    notes: list[str] = []
    env = os.environ.get("FFMPEG_SKILL_DIR")
    if env:
        d = pathlib.Path(env).expanduser()
        if (d / "scripts" / "check.py").is_file():
            return d, notes
        notes.append(f"FFMPEG_SKILL_DIR={env} 下没有 scripts/check.py，改找 ~/.agents/skills/ffmpeg-skill")
    d = pathlib.Path.home() / ".agents" / "skills" / "ffmpeg-skill"
    if (d / "scripts" / "check.py").is_file():
        return d, notes
    return None, notes

def skill_identity(skill_dir: pathlib.Path) -> dict[str, Any]:
    info: dict[str, Any] = {"dir": str(skill_dir), "commit": None, "version": None}
    try:
        p = subprocess.run(["git", "-C", str(skill_dir), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        if p.returncode == 0 and p.stdout.strip():
            info["commit"] = p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        info["version"] = json.loads((skill_dir / "package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        pass
    return info

def run_upstream_check(skill_dir: pathlib.Path, video: pathlib.Path) -> dict[str, Any]:
    """跑 check.py --content --json，解析 checks 数组。解析失败写进 parse_error，由调用方转成警告。"""
    out = skill_identity(skill_dir)
    out.update({"available": True, "exit_code": None, "rows": [], "parse_error": None})
    check = skill_dir / "scripts" / "check.py"
    try:
        p = subprocess.run([sys.executable, "-B", str(check), str(video), "--content", "--json"],
                           capture_output=True, text=True, timeout=UPSTREAM_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        out["parse_error"] = f"check.py 超过 {UPSTREAM_TIMEOUT_SEC} 秒没跑完"
        return out
    except OSError as e:
        out["parse_error"] = f"check.py 启动失败：{e}"
        return out
    out["exit_code"] = p.returncode
    try:
        doc = json.loads(p.stdout)
    except ValueError as e:
        tail = (p.stderr.strip().splitlines() or [""])[-1][:200]
        out["parse_error"] = f"check.py 输出不是 JSON（{e}）；stderr 末行：{tail}"
        return out
    checks = doc.get("checks") if isinstance(doc, dict) else None
    if not isinstance(checks, list):
        msg = ""
        if isinstance(doc, dict) and isinstance(doc.get("error"), dict):
            msg = str(doc["error"].get("message", ""))[:200]
        out["parse_error"] = "check.py 输出里没有 checks 数组" + (f"（{msg}）" if msg else "")
        return out
    rows = [c for c in checks if isinstance(c, dict)]
    out["rows_seen"] = len(rows)
    # 报告里只留内容检查那几行，以及上游自己判了 FAIL 的行
    out["rows"] = [
        {"check": r.get("check"), "status": r.get("status"), "value": r.get("value")}
        for r in rows if r.get("check") in UPSTREAM_ROWS or r.get("status") == "FAIL"
    ]
    return out

# ---------------------------------------------------------------------------
# IR
# ---------------------------------------------------------------------------
def load_ir(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        raise InputError(f"--ir 指定的文件不存在：{path}")
    try:
        ir = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InputError(f"--ir 读不了或不是 JSON：{path}（{e}）")
    if not isinstance(ir, dict) or not isinstance(ir.get("shots"), list):
        raise InputError(f"--ir 里没有 shots 列表：{path}")
    return ir

def check_against_ir(ir: dict[str, Any], media: dict[str, Any], fails: list[str], warns: list[str],
                     decoded_frames: int | None = None) -> dict[str, Any]:
    info: dict[str, Any] = {"fps": ir.get("fps"), "resolution": ir.get("resolution")}
    try:
        ir_fps = float(ir["fps"])
        if abs(ir_fps - media["fps"]) > 0.01:
            fails.append(f"帧率 {media['fps']} 与 IR 的 fps {ir['fps']} 不一致")
    except (KeyError, TypeError, ValueError):
        warns.append("IR 里没有可用的 fps，帧率没和 IR 对照")
    res = ir.get("resolution")
    try:
        if isinstance(res, str):
            w, h = (int(x) for x in re.split(r"[x×*]", res.lower()))
        else:
            w, h = int(res[0]), int(res[1])
        if (w, h) != (media["width"], media["height"]):
            fails.append(f"分辨率 {media['width']}×{media['height']} 与 IR 的 resolution {w}×{h} 不一致")
    except (KeyError, TypeError, ValueError, IndexError):
        warns.append("IR 里没有可用的 resolution，分辨率没和 IR 对照")
    if decoded_frames is not None:
        shots = ir.get("shots")
        expected = shots[-1].get("end_frame") if shots and isinstance(shots[-1], dict) else None
        if type(expected) is not int or expected <= 0:
            warns.append("分镜缺少有效的末镜 end_frame，未核对交付帧数")
        elif decoded_frames != expected:
            fails.append(f"逐帧扫描得到 {decoded_frames} 帧，分镜要求 {expected} 帧。"
                         "核对样片与正片版本、导出范围和解码日志。")
    return info

# ---------------------------------------------------------------------------
# 证据图
# ---------------------------------------------------------------------------
_PILLOW_WARNED = False

def _overlay_label_pillow(img_path: pathlib.Path, label: str) -> bool:
    """用 Pillow 在单帧左上角写时间码（本机 ffmpeg 没有 drawtext）。没装 Pillow 返回 False。"""
    try:
        from PIL import Image, ImageDraw  # type: ignore
    except ImportError:
        return False
    with Image.open(img_path) as im:
        im = im.convert("RGB")
        draw = ImageDraw.Draw(im)
        width = int(draw.textlength(label)) + 12
        draw.rectangle([0, 0, width, 22], fill=(12, 14, 20))
        draw.text((6, 5), label, fill=(245, 248, 255))
        im.save(img_path)
    return True

def _label(img_path: pathlib.Path, label: str, errors: list[str]) -> None:
    global _PILLOW_WARNED
    try:
        ok = _overlay_label_pillow(img_path, label)
    except Exception as e:  # 标注失败不影响出图
        errors.append(f"时间码标注失败（{img_path.name}）：{type(e).__name__}: {e}")
        return
    if not ok and not _PILLOW_WARNED:
        _PILLOW_WARNED = True
        errors.append("没装 Pillow，证据图没有时间码标注（pip install pillow）")

def _ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], capture_output=True, text=True)

def frame_time(t: float, fps: float) -> float:
    """按最近显示帧标注实际采样时刻。"""
    return round(round(t * fps) / fps, 6) if fps > 0 else t

def frame_seek(t: float, fps: float) -> str:
    # -ss 返回不早于目标时刻的首帧。从相邻两帧的中点开始，兼容时钟检查允许的帧内偏差。
    start = (round(t * fps) - .5) / fps if fps > 0 else t
    return f"{max(0., start):.9f}"

def extract_frame(video: pathlib.Path, t: float, out_png: pathlib.Path, width: int,
                  fps: float | None = None) -> bool:
    out_png.unlink(missing_ok=True)
    if fps is None:
        fps = probe_media(video)["fps"]
    p = _ffmpeg(["-ss", frame_seek(t, fps), "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-2", str(out_png)])
    return p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0

def tile_images(frames: list[pathlib.Path], out_path: pathlib.Path, cols: int, padding: int, margin: int, bg: str) -> None:
    rows = (len(frames) + cols - 1) // cols
    inputs: list[str] = []
    for fp in frames:
        inputs += ["-i", str(fp)]
    concat = "".join(f"[{i}:v]" for i in range(len(frames)))
    p = _ffmpeg([
        *inputs, "-filter_complex",
        f"{concat}concat=n={len(frames)}:v=1:a=0,tile={cols}x{rows}:padding={padding}:margin={margin}:color={bg}",
        "-frames:v", "1", "-q:v", "3", str(out_path),
    ])
    if p.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"拼图失败：{p.stderr.strip()[-200:]}")

def build_contact_sheet(video: pathlib.Path, out_path: pathlib.Path, vdur: float, fps: float,
                        errors: list[str]) -> dict[str, Any]:
    """约每 10 秒一帧，最少 12 帧，最多 48 帧。时刻按视频流时长算，末帧留 2 帧余量。抽不到的帧跳过并记录。"""
    count = min(CONTACT_MAX_FRAMES, max(CONTACT_MIN_FRAMES, math.ceil(vdur / CONTACT_SECONDS_PER_FRAME)))
    margin = 2.0 / fps if fps > 0 else 0.07
    last_t = max(0.0, vdur - margin)
    first_t = min(0.25, last_t)
    times = [frame_time(first_t + (last_t - first_t) * i / (count - 1), fps) for i in range(count)]
    cols = 4 if count <= 24 else 6
    kept: list[pathlib.Path] = []
    used: list[float] = []
    skipped: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for i, ts in enumerate(times):
            fp = pathlib.Path(td) / f"f_{i:02d}.png"
            if not extract_frame(video, ts, fp, CONTACT_FRAME_WIDTH, fps):
                skipped.append({"t": ts, "reason": "抽不到帧"})
                continue
            _label(fp, f"t={ts:.2f}s", errors)
            kept.append(fp)
            used.append(ts)
        if not kept:
            raise RuntimeError("联系表一帧都没抽到")
        tile_images(kept, out_path, cols, 6, 8, "0x111318")
    return {"path": str(out_path), "frames": len(used), "timestamps": used, "skipped": skipped}

def build_opening_strip(video: pathlib.Path, out_path: pathlib.Path, vdur: float, fps: float,
                        errors: list[str]) -> dict[str, Any]:
    """开场 0 到 1 秒的 6 帧条（0、0.2、0.4、0.6、0.8、1.0 秒）。"""
    margin = 2.0 / fps if fps > 0 else 0.07
    limit = max(0.0, vdur - margin)
    times = [frame_time(min(i * 0.2, limit), fps) for i in range(6)]
    kept: list[pathlib.Path] = []
    used: list[float] = []
    skipped: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for i, ts in enumerate(times):
            fp = pathlib.Path(td) / f"o_{i}.png"
            if not extract_frame(video, ts, fp, OPENING_FRAME_WIDTH, fps):
                skipped.append({"t": ts, "reason": "抽不到帧"})
                continue
            _label(fp, f"t={ts:.2f}s", errors)
            kept.append(fp)
            used.append(ts)
        if not kept:
            raise RuntimeError("开场条一帧都没抽到")
        tile_images(kept, out_path, 6, 2, 0, "0x111318")
    return {"path": str(out_path), "timestamps": used, "skipped": skipped}

def build_mobile_sheet(video: pathlib.Path, out_path: pathlib.Path, vdur: float, fps: float,
                       platform: str, vertical: bool) -> dict[str, Any]:
    """360px 宽的 4 帧拼图。竖屏成片叠加平台界面遮挡红框（经验值），横屏成片不画红框。"""
    margin = 2.0 / fps if fps > 0 else 0.07
    pts = [min(0.25, vdur * 0.1), vdur * 0.28, vdur * 0.58, max(0.0, vdur - 1.5)]
    pts = [frame_time(min(t, max(0.0, vdur - margin)), fps) for t in pts]
    vf = "scale=360:-2"
    if vertical:
        top, bot, left, right = PLATFORM_SAFE_ZONES.get(platform, PLATFORM_SAFE_ZONES["douyin"])
        vf += (
            f",drawbox=x=0:y=0:w=iw:h=ih*{top:.3f}:color=red@0.28:t=fill"
            f",drawbox=x=0:y=ih*(1-{bot:.3f}):w=iw:h=ih*{bot:.3f}:color=red@0.28:t=fill"
            f",drawbox=x=iw*(1-{right:.3f}):y=ih*{top:.3f}:w=iw*{right:.3f}:h=ih*(1-{top+bot:.3f}):color=orange@0.22:t=fill"
            f",drawbox=x=iw*{left:.3f}:y=ih*{top:.3f}:w=iw*(1-{left+right:.3f}):h=ih*(1-{top+bot:.3f}):color=lime@0.8:t=2"
        )
    kept: list[pathlib.Path] = []
    skipped: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for i, ts in enumerate(pts):
            fp = pathlib.Path(td) / f"m_{i}.png"
            fp.unlink(missing_ok=True)
            p = _ffmpeg(["-ss", frame_seek(ts, fps), "-i", str(video), "-frames:v", "1", "-vf", vf, str(fp)])
            if p.returncode == 0 and fp.exists() and fp.stat().st_size > 0:
                kept.append(fp)
            else:
                skipped.append({"t": ts, "reason": "抽不到帧"})
        if not kept:
            raise RuntimeError("手机端拼图一帧都没抽到")
        tile_images(kept, out_path, 4, 8, 8, "0x0d0f14")
    return {"path": str(out_path), "timestamps": pts, "skipped": skipped,
            "safe_zone": "红框比例为经验值，未对照平台文档" if vertical else None}

def build_cut_strip(video: pathlib.Path, out_path: pathlib.Path, cut_frame: int, fps: float,
                    has_audio: bool, errors: list[str], marker: str = "CUT") -> dict[str, Any]:
    """切点前 3 帧加后 3 帧的连续帧条，下面接同一时间窗的音频波形（红线对着 cut_frame）。
    闪帧条复用它，cut_frame 传闪帧的第一帧，marker 传 FLASH。"""
    n = CUT_FRAMES_EACH_SIDE * 2
    first = cut_frame - CUT_FRAMES_EACH_SIDE
    start = frame_seek(first / fps, fps)
    with tempfile.TemporaryDirectory() as td:
        tdir = pathlib.Path(td)
        p = _ffmpeg(["-ss", start, "-i", str(video), "-fps_mode", "passthrough", "-frames:v", str(n),
                     "-vf", f"scale={CUT_FRAME_WIDTH}:-2", str(tdir / "c_%d.png")])
        frames = sorted(tdir.glob("c_*.png"), key=lambda x: int(x.stem.split("_")[1]))
        if p.returncode != 0 or not frames:
            raise RuntimeError(f"切点帧条抽帧失败：{p.stderr.strip()[-160:]}")
        for i, fp in enumerate(frames):
            idx = first + i
            tag = f" {marker}" if idx == cut_frame else ""
            _label(fp, f"f{idx} {idx / fps:.3f}s{tag}", errors)
        strip = tdir / "strip.png"
        tile_images(frames, strip, n, 0, 0, "0x111318")
        if not has_audio:
            _to_jpg(strip, out_path)
            return {"frames": len(frames), "audio": False}
        wave = tdir / "wave.png"
        width = CUT_FRAME_WIDTH * n
        mid_x = width // 2 - 1
        w = _ffmpeg(["-ss", f"{first / fps:.4f}", "-t", f"{n / fps:.4f}", "-i", str(video), "-filter_complex",
                     f"[0:a:0]showwavespic=s={width}x120:colors=0x4fd1c5|0x63b3ed:split_channels=0,"
                     f"drawbox=x={mid_x}:y=0:w=2:h=120:color=red@0.9:t=fill[w]",
                     "-map", "[w]", "-frames:v", "1", str(wave)])
        if w.returncode != 0 or not wave.exists():
            errors.append(f"切点 f{cut_frame} 波形没画出来，只出了帧条")
            _to_jpg(strip, out_path)
            return {"frames": len(frames), "audio": False}
        v = _ffmpeg(["-i", str(strip), "-i", str(wave), "-filter_complex",
                     f"[0:v]scale={width}:-2[top];[top][1:v]vstack=inputs=2", "-frames:v", "1", "-q:v", "3", str(out_path)])
        if v.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"切点条合成失败：{v.stderr.strip()[-160:]}")
    return {"frames": len(frames), "audio": True}

def _to_jpg(src: pathlib.Path, dst: pathlib.Path) -> None:
    p = _ffmpeg(["-i", str(src), "-frames:v", "1", "-q:v", "3", str(dst)])
    if p.returncode != 0 or not dst.exists():
        raise RuntimeError(f"转 jpg 失败：{p.stderr.strip()[-160:]}")

def pick_cuts(cuts: list[dict[str, Any]], limit: int = CUT_STRIP_MAX) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """全量出图；超过 limit 个时均匀抽 limit 个，返回 (出图的, 跳过的)。"""
    n = len(cuts)
    if n <= limit:
        return cuts, []
    keep = {round(i * (n - 1) / (limit - 1)) for i in range(limit)}
    return [c for i, c in enumerate(cuts) if i in keep], [c for i, c in enumerate(cuts) if i not in keep]

def collect_cuts(args: argparse.Namespace, ir: dict[str, Any] | None, media: dict[str, Any], vdur: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (可出图的切点, 越界被丢掉的切点)。切点按秒存，出图时再换成视频帧号。"""
    fps = media["fps"]
    raw: list[tuple[float, str | None]] = []
    if args.cuts:
        try:
            raw += [(float(x), None) for x in args.cuts.split(",") if x.strip()]
        except ValueError:
            raise InputError(f"--cuts 要写成逗号分隔的秒数，如 3.5,12.2；收到：{args.cuts}")
    if ir:
        try:
            ir_fps = float(ir["fps"])
        except (KeyError, TypeError, ValueError):
            ir_fps = fps
        for s in ir.get("shots", [])[1:]:
            try:
                raw.append((float(s["start_frame"]) / ir_fps, str(s.get("id")) if s.get("id") is not None else None))
            except (KeyError, TypeError, ValueError):
                continue
    good: dict[int, dict[str, Any]] = {}
    dropped: list[dict[str, Any]] = []
    total_frames = round(vdur * fps) if fps else 0
    for sec, sid in sorted(raw):
        frame = round(sec * fps) if fps else 0
        item = {"frame": frame, "sec": round(frame / fps, 3) if fps else sec, "shot": sid}
        if frame < CUT_FRAMES_EACH_SIDE or frame > total_frames - CUT_FRAMES_EACH_SIDE:
            dropped.append({**item, "reason": "离片头片尾不足 3 帧"})
        elif frame not in good:
            good[frame] = item
    return [good[k] for k in sorted(good)], dropped

def build_rhythm_barcode(
    video: pathlib.Path,
    out_path: pathlib.Path,
    vdur: float,
    cuts: list[dict[str, Any]],
    ir: dict[str, Any] | None,
) -> dict[str, Any]:
    """生成三轨视觉节律总览图 rhythm-barcode.jpg，运动数据同时供高静止检查使用：
      - 上轨（120px）：全片 Movie Barcode 色带，每采样点压为 1 列，一眼看色板一致度与串色；
      - 中轨（120px）：基于相邻采样帧 L1 像素差的运动强度曲线（0–100），看“前冲后死”与节律起伏；
      - 下轨（46px）：时间刻度、切点红线与可选 IR density_tier 色条。
    """
    try:
        from PIL import Image, ImageDraw  # type: ignore
    except ImportError:
        raise RuntimeError("没装 Pillow，无法绘制 rhythm-barcode.jpg")

    if vdur <= 0:
        raise RuntimeError("视频时长为 0")

    # 自适应采样率：默认 4 fps（每 0.25s 一帧），长片自动降采样控在 BARCODE_MAX_SAMPLES 以内
    sample_fps = min(4.0, max(0.5, BARCODE_MAX_SAMPLES / vdur))
    sw, sh = 16, 120
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-i", str(video),
        "-vf", f"fps={sample_fps:.4f},scale={sw}:{sh}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError(f"采样解码失败：{p.stderr.decode(errors='ignore').strip()[-160:]}")

    frame_bytes = sw * sh * 3
    raw = p.stdout
    n_frames = len(raw) // frame_bytes
    if n_frames < 2:
        raise RuntimeError("有效采样帧不足 2 帧")

    # 提取每帧 1×sh 平均色柱 + 计算相邻帧 L1 运动强度
    cols_rgb: list[bytes] = []
    diffs: list[float] = [0.0]
    prev_small: bytes | None = None
    for idx in range(n_frames):
        base = idx * frame_bytes
        col = bytearray(sh * 3)
        # 色带按行压缩。运动比较保留缩略帧的空间位置，否则横移会在行平均时抵消。
        cur_small = raw[base:base + frame_bytes]
        for y in range(sh):
            row_off = base + y * sw * 3
            r_sum = g_sum = b_sum = 0
            for x in range(sw):
                o = row_off + x * 3
                r_sum += raw[o]
                g_sum += raw[o + 1]
                b_sum += raw[o + 2]
            col[y * 3] = r_sum // sw
            col[y * 3 + 1] = g_sum // sw
            col[y * 3 + 2] = b_sum // sw
        cols_rgb.append(bytes(col))
        if prev_small is not None:
            l1 = sum(abs(a - b) for a, b in zip(cur_small, prev_small)) / len(cur_small)
            diffs.append(round(l1, 2))
        prev_small = cur_small

    # 画布固定 1200 宽，上轨 120 + 间隔 14 + 中轨 120 + 间隔 10 + 下轨 46 = 310 高
    cw = 1200
    top_h, mid_h, bot_h = 120, 120, 46
    mid_y = top_h + 14
    bot_y = mid_y + mid_h + 10
    ch = bot_y + bot_h

    canvas = Image.new("RGB", (cw, ch), (15, 17, 22))
    # 1. 上轨：把 n_frames×sh 条带平滑缩放到 cw×top_h
    raw_strip = Image.new("RGB", (n_frames, sh))
    for i, col_b in enumerate(cols_rgb):
        col_im = Image.frombytes("RGB", (1, sh), col_b)
        raw_strip.paste(col_im, (i, 0))
    barcode = raw_strip.resize((cw, top_h), Image.Resampling.BILINEAR)
    canvas.paste(barcode, (0, 0))

    draw = ImageDraw.Draw(canvas)
    # 2. 中轨：运动包络折线（归一到 max(25.0, max_diff) 避免全片平缓时噪点拉满）
    draw.rectangle([0, mid_y, cw - 1, mid_y + mid_h], fill=(20, 23, 30))
    peak_diff = max(diffs) if diffs else 0.0
    scale_max = max(25.0, peak_diff)
    pts: list[tuple[int, int]] = []
    for i, d in enumerate(diffs):
        x = int(i * (cw - 1) / max(1, n_frames - 1))
        y = mid_y + mid_h - 6 - int((min(d, scale_max) / scale_max) * (mid_h - 18))
        pts.append((x, y))
    if len(pts) >= 2:
        draw.line(pts, fill=(76, 196, 148), width=2)
    draw.rectangle([6, mid_y + 4, 240, mid_y + 22], fill=(12, 14, 20))
    avg_diff = round(sum(diffs[1:]) / max(1, len(diffs) - 1), 2)
    low_motion_ratio = round(sum(1 for d in diffs[1:] if d < 1.5) / max(1, len(diffs) - 1), 3)
    draw.text((10, mid_y + 7), f"MOTION L1 avg={avg_diff} max={peak_diff:.1f} calm={low_motion_ratio*100:.0f}%", fill=(220, 230, 240))

    # 3. 下轨：时间刻度、IR density_tier 标色与切点竖线
    draw.rectangle([0, bot_y, cw - 1, ch - 1], fill=(12, 14, 18))
    tier_colors = {
        "atmosphere": (56, 130, 178),
        "mechanism": (56, 178, 134),
        "climax": (224, 92, 74),
    }
    if ir and isinstance(ir.get("shots"), list):
        try:
            ir_fps = float(ir.get("fps", 30))
        except (TypeError, ValueError):
            ir_fps = 30.0
        for s in ir["shots"]:
            tier = s.get("density_tier")
            if tier in tier_colors and isinstance(s.get("start_frame"), int) and isinstance(s.get("end_frame"), int):
                x0 = int(max(0.0, min(1.0, (s["start_frame"] / ir_fps) / vdur)) * (cw - 1))
                x1 = int(max(0.0, min(1.0, (s["end_frame"] / ir_fps) / vdur)) * (cw - 1))
                draw.rectangle([x0, bot_y + 2, max(x0 + 1, x1), bot_y + 12], fill=tier_colors[tier])

    for c in cuts:
        cx = int(max(0.0, min(1.0, c["sec"] / vdur)) * (cw - 1))
        draw.line([(cx, mid_y), (cx, bot_y + 16)], fill=(228, 86, 74), width=1)

    ticks = 8
    for i in range(ticks + 1):
        tx = int(i * (cw - 48) / ticks) + 4
        ts = vdur * i / ticks
        draw.text((tx, bot_y + 22), f"{ts:.1f}s", fill=(155, 162, 175))

    canvas.save(out_path, quality=92)
    return {
        "path": str(out_path),
        "samples": n_frames,
        "sample_fps": round(sample_fps, 3),
        "motion_l1_avg": avg_diff,
        "motion_l1_max": round(peak_diff, 2),
        "calm_ratio": low_motion_ratio,
        "note": "上轨按行取平均色，中轨比较相邻的 16×120 缩略帧对应像素，下轨标切点与密度。片长 >= 15s 且同时满足 calm_ratio >= 0.90 与 motion_l1_avg < 0.80 时默认判 FAIL",
    }

def file_label(shot_id: str) -> str:
    """只用于输出文件名，索引仍保留原始镜头名。"""
    return re.sub(r"[^\w.-]+", "_", shot_id)[:48]

def build_motion_strips(
    video: pathlib.Path,
    out_dir: pathlib.Path,
    vdur: float,
    fps: float,
    ir: dict[str, Any] | None,
    errors: list[str],
) -> dict[str, Any]:
    """抽样镜头的镜内 0.25s 等间隔 6 帧动效轨迹条（最多 MOTION_STRIP_MAX 张），供审片人肉眼看单镜动效质感。"""
    span = MOTION_STRIP_STEP_SEC * (MOTION_STRIP_FRAMES - 1)
    margin = 2.0 / fps if fps > 0 else 0.07
    max_start = max(0.0, vdur - span - margin)
    windows: list[tuple[float, str]] = []

    if ir and isinstance(ir.get("shots"), list) and ir["shots"]:
        try:
            ir_fps = float(ir.get("fps", fps or 30))
        except (TypeError, ValueError):
            ir_fps = fps or 30.0
        cands: list[tuple[float, str]] = []
        for s in ir["shots"]:
            sf, ef = s.get("start_frame"), s.get("end_frame")
            if isinstance(sf, int) and isinstance(ef, int) and (ef - sf) / ir_fps >= span + 0.2:
                st = sf / ir_fps
                if st <= max_start:
                    cands.append((round(st, 3), str(s.get("id") or f"f{sf}")))
        if len(cands) <= MOTION_STRIP_MAX:
            windows = cands
        else:
            keep = {round(i * (len(cands) - 1) / (MOTION_STRIP_MAX - 1)) for i in range(MOTION_STRIP_MAX)}
            windows = [c for i, c in enumerate(cands) if i in keep]
    else:
        # 没有 IR 时按片长挑 3 段（含开场后进入正片、中段、后段）
        ratios = [0.02, 0.42, 0.72] if vdur >= 8.0 else [0.02, 0.45]
        for idx, r in enumerate(ratios, 1):
            st = round(min(max_start, vdur * r), 3)
            windows.append((st, f"seg{idx:02d}"))

    shown: list[dict[str, Any]] = []
    if not windows:
        return {"shown": shown, "note": "视频过短，跳过镜内动效轨迹条"}

    mdir = out_dir / "motion-strips"
    mdir.mkdir(exist_ok=True)
    for i, (start_t, label_id) in enumerate(windows, 1):
        out_jpg = mdir / f"motion_{i:02d}_{file_label(label_id)}_{start_t:.2f}s.jpg"
        kept: list[pathlib.Path] = []
        used: list[float] = []
        try:
            with tempfile.TemporaryDirectory() as td:
                for k in range(MOTION_STRIP_FRAMES):
                    ts = frame_time(min(vdur - margin, start_t + k * MOTION_STRIP_STEP_SEC), fps)
                    fp = pathlib.Path(td) / f"ms_{k}.png"
                    if extract_frame(video, ts, fp, MOTION_FRAME_WIDTH, fps):
                        _label(fp, f"{label_id} f{round(ts*fps)} ({ts:.3f}s)", errors)
                        kept.append(fp)
                        used.append(ts)
                if kept:
                    tile_images(kept, out_jpg, len(kept), 2, 0, "0x111318")
                    shown.append({"id": label_id, "start_sec": start_t, "timestamps": used, "path": str(out_jpg)})
        except Exception as e:
            errors.append(f"动效轨迹条 {label_id}（{start_t:.2f}s）出图失败：{type(e).__name__}: {e}")

    return {
        "shown": shown,
        "step_sec": MOTION_STRIP_STEP_SEC,
        "note": f"每段按 {MOTION_STRIP_STEP_SEC}s 等间隔抽 {MOTION_STRIP_FRAMES} 帧，供审片人核查单镜进出场、错峰与停顿",
    }

def interval_strips(video, out, scan, fps, errors):
    """把低亮度或长静止区间放回上下文。检测到大片暗色时，画面里仍可能有标题或图线。"""
    events = [dict(s, kind=key) for key, threshold in (("black", BLACK_FAIL_SEC), ("frozen", FREEZE_FAIL_SEC))
              for s in scan[key] if s["duration"] >= threshold]
    chosen, skipped = pick_cuts(sorted(events, key=lambda s: s["start"]))
    result = {"shown": [], "skipped": [dict(s, reason="按时间分布抽样") for s in skipped]}
    last = scan["luma_frames_read"] - 1
    for idx, event in enumerate(chosen, 1):
        try:
            if fps <= 0 or last < 0 or (scan.get("frame_clock") or {}).get("first_mismatch") is not None:
                raise ValueError("无法用固定帧率定位，按报告秒数复核原片")
            start = round(event["start"] * fps)
            end = round(event["end"] * fps)
            positions = sorted({max(0, min(last, i)) for i in (start-1, (start+end)//2, end+1)})
            dest = out / "interval-strips" / f"{idx:02d}-{event['kind']}-{start}.jpg"
            dest.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory() as folder:
                images = []
                for frame in positions:
                    path = pathlib.Path(folder) / f"{frame}.png"
                    if not extract_frame(video, frame/fps, path, CONTACT_FRAME_WIDTH, fps):
                        raise RuntimeError(f"抽不到第 {frame} 帧")
                    _label(path, f"f{frame}  {frame/fps:.3f}s", errors)
                    images.append(path)
                tile_images(images, dest, len(images), 4, 4, "0x111318")
            result["shown"].append(dict(event, path=str(dest), frames=positions))
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"{event['kind']} {event['start']:.3f}s 区间复核图：{exc}")
            result["skipped"].append(dict(event, reason=str(exc)))
    return result

def build_evidence(args: argparse.Namespace, media: dict[str, Any], cuts: list[dict[str, Any]],
                   dropped_cuts: list[dict[str, Any]], spikes: list[dict[str, Any]],
                   ir: dict[str, Any] | None = None) -> dict[str, Any]:
    """逐项出图，每项失败只记进 errors，不影响其他项。"""
    ev: dict[str, Any] = {"errors": []}
    errors: list[str] = ev["errors"]
    vdur = media["video_duration_sec"] or media["duration_sec"]
    fps = media["fps"]
    out = args.out_dir

    try:
        ev["contact_sheet"] = build_contact_sheet(args.video, out / "contact-sheet.jpg", vdur, fps, errors)
    except Exception as e:
        errors.append(f"联系表失败：{type(e).__name__}: {e}")
    try:
        ev["opening_strip"] = build_opening_strip(args.video, out / "opening-strip.jpg", vdur, fps, errors)
    except Exception as e:
        errors.append(f"开场条失败：{type(e).__name__}: {e}")

    vertical = media["height"] > media["width"]
    name = f"mobile-safe-360px-{args.platform}.jpg" if vertical else "mobile-360px.jpg"
    try:
        ev["mobile_sheet"] = build_mobile_sheet(args.video, out / name, vdur, fps, args.platform, vertical)
    except Exception as e:
        errors.append(f"手机端拼图失败：{type(e).__name__}: {e}")

    shown, skipped = pick_cuts(cuts)
    strips: list[dict[str, Any]] = []
    if shown:
        sdir = out / "cut-strips"
        try:
            sdir.mkdir(exist_ok=True)
        except OSError as e:
            errors.append(f"切点条目录建不了：{e}")
            skipped += [{**c, "reason": "目录建不了"} for c in shown]
            shown = []
        for i, c in enumerate(shown, 1):
            sid = f"_{file_label(str(c['shot']))}" if c.get("shot") else ""
            sp = sdir / f"cut_{i:02d}{sid}_f{c['frame']}_{c['sec']:.2f}s.jpg"
            try:
                info = build_cut_strip(args.video, sp, c["frame"], fps, media["has_audio"], errors)
                strips.append({**c, "path": str(sp), **info})
            except Exception as e:
                errors.append(f"切点 f{c['frame']}（{c['sec']:.2f}s）出图失败：{type(e).__name__}: {e}")
                skipped.append({**c, "reason": "出图失败"})
    ev["cut_strips"] = {
        "total_cuts": len(cuts),
        "shown": strips,
        "skipped": skipped,
        "dropped_out_of_range": dropped_cuts,
        "note": f"每个切点出前 {CUT_FRAMES_EACH_SIDE} 帧加后 {CUT_FRAMES_EACH_SIDE} 帧；超过 {CUT_STRIP_MAX} 个切点时均匀抽 {CUT_STRIP_MAX} 个",
    }

    # 亮度突变：每处出前 3 帧加后 3 帧；最多 FLASH_STRIP_MAX 张，超过的取亮度跳变最大的，其余记进 skipped
    total_frames = round(vdur * fps) if fps else 0
    in_range = [s for s in spikes if CUT_FRAMES_EACH_SIDE <= s["frame"] <= total_frames - CUT_FRAMES_EACH_SIDE]
    dropped_flash = [{**s, "reason": "离片头片尾不足 3 帧"} for s in spikes if s not in in_range]
    ranked = sorted(in_range, key=lambda s: -abs(s["delta"]))
    f_shown = sorted(ranked[:FLASH_STRIP_MAX], key=lambda s: s["t"])
    f_skipped = [{**s, "reason": f"超过 {FLASH_STRIP_MAX} 张，按亮度跳变从大到小取"} for s in ranked[FLASH_STRIP_MAX:]]
    f_strips: list[dict[str, Any]] = []
    if f_shown:
        fdir = out / "flash-strips"
        try:
            fdir.mkdir(exist_ok=True)
        except OSError as e:
            errors.append(f"闪帧条目录建不了：{e}")
            f_skipped += [{**s, "reason": "目录建不了"} for s in f_shown]
            f_shown = []
        for i, s in enumerate(f_shown, 1):
            sp = fdir / f"flash_{i:02d}_f{s['frame']}_{s['t']:.2f}s.jpg"
            try:
                info = build_cut_strip(args.video, sp, s["frame"], fps, media["has_audio"], errors, marker="FLASH")
                f_strips.append({**s, "path": str(sp), **info})
            except Exception as e:
                errors.append(f"闪帧 f{s['frame']}（{s['t']:.2f}s）出图失败：{type(e).__name__}: {e}")
                f_skipped.append({**s, "reason": "出图失败"})
    ev["flash_strips"] = {
        "total": len(spikes),
        "shown": f_strips,
        "skipped": f_skipped,
        "dropped_out_of_range": dropped_flash,
        "note": f"每处亮度突变出前 {CUT_FRAMES_EACH_SIDE} 帧加后 {CUT_FRAMES_EACH_SIDE} 帧；最多 {FLASH_STRIP_MAX} 张",
    }

    try:
        ev["rhythm_barcode"] = build_rhythm_barcode(args.video, out / "rhythm-barcode.jpg", vdur, cuts, ir)
    except Exception as e:
        errors.append(f"节奏色带图失败：{type(e).__name__}: {e}")

    try:
        ev["motion_strips"] = build_motion_strips(args.video, out, vdur, fps, ir, errors)
    except Exception as e:
        errors.append(f"动效轨迹条失败：{type(e).__name__}: {e}")
    return ev

# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def write_report(report: dict[str, Any], path: pathlib.Path) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = pathlib.Path(tmp) / path.name
        stage.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        stage.replace(path)

def judge_content(scan: dict[str, Any], upstream: dict[str, Any] | None, has_audio: bool,
                  fails: list[str], warns: list[str]) -> None:
    if scan["ffmpeg_returncode"] != 0:
        fails.append(f"内建内容扫描没跑完（ffmpeg 退出码 {scan['ffmpeg_returncode']}）：{scan.get('ffmpeg_stderr_tail')}")
    black_fail = [s for s in scan["black"] if s["duration"] >= BLACK_FAIL_SEC]
    black_short = [s for s in scan["black"] if s["duration"] < BLACK_FAIL_SEC]
    if black_fail:
        fails.append("黑场 ≥ {:.1f}s：{}".format(BLACK_FAIL_SEC, "、".join(f"{fmt_span(s['start'], s['end'])}（{s['duration']:.2f}s）" for s in black_fail)))
    if black_short:
        warns.append("短黑段（< {:.1f}s，没判失败，请在证据图里确认是有意的暗场）：{}".format(
            BLACK_FAIL_SEC, "、".join(fmt_span(s["start"], s["end"]) for s in black_short)))
    frozen_fail = [s for s in scan["frozen"] if s["duration"] >= FREEZE_FAIL_SEC]
    if frozen_fail:
        fails.append("画面静止 ≥ {:.1f}s：{}".format(FREEZE_FAIL_SEC, "、".join(f"{fmt_span(s['start'], s['end'])}（{s['duration']:.2f}s）" for s in frozen_fail)))
    silence_fail = [s for s in scan["silence"] if s["duration"] > SILENCE_FAIL_SEC]
    if silence_fail:
        fails.append("静音 > {:.1f}s：{}".format(SILENCE_FAIL_SEC, "、".join(f"{fmt_span(s['start'], s['end'])}（{s['duration']:.2f}s）" for s in silence_fail)))

    spikes = scan["luma_spikes"]
    if spikes:
        shown = "、".join(f"{s['t']:.2f}s（f{s['frame']}，{s['frames']} 帧，亮度 {s['from_luma']:g}→{s['peak_luma']:g}）" for s in spikes[:10])
        more = f" 等共 {len(spikes)} 处" if len(spikes) > 10 else ""
        warns.append(f"亮度突变 {len(spikes)} 处（连续 1 到 {LUMA_MAX_FRAMES} 帧比前一帧跳变 ≥ {LUMA_JUMP:g}，之后回到原亮度；"
                     f"没判失败，有意的闪白或暗闪也会命中，请看 flash-strips 判断是效果还是残帧）：{shown}{more}")
    elif scan["luma_frames_read"] == 0 and scan["ffmpeg_returncode"] == 0:
        warns.append("亮度扫描没读到任何帧，闪帧没有检查")

    if upstream is None:
        warns.append("没找到 ffmpeg-skill，上游的闪帧（flashes）、数字爆断（dropouts）、首帧纯色没有检查；闪帧只有上面的亮度扫描")
        return
    if upstream.get("parse_error"):
        warns.append(f"ffmpeg-skill 内容检查没拿到结果：{upstream['parse_error']}")
        return
    rows = {r["check"]: r for r in upstream["rows"]}
    for name in UPSTREAM_ROWS:
        r = rows.get(name)
        if r is None:
            if name in ("silence", "dropouts") and not has_audio:
                continue
            warns.append(f"ffmpeg-skill 输出里没有 {name} 这一行，没能核对")
        elif r["status"] != "PASS":
            fails.append(f"ffmpeg-skill {name} 为 {r['status']}：{r['value']}")
    for r in upstream["rows"]:
        if r["status"] == "FAIL" and r["check"] not in UPSTREAM_ROWS:
            fails.append(f"ffmpeg-skill {r['check']} 为 FAIL：{r['value']}")

def main() -> int:
    ap = argparse.ArgumentParser(
        description="video-studio 成片质检：数值硬检查加审片证据图。退出码 0 通过，1 有 FAIL，2 参数或输入有误。")
    ap.add_argument("video", type=pathlib.Path)
    ap.add_argument("--out-dir", type=pathlib.Path, required=True)
    ap.add_argument("--platform", choices=list(PLATFORM_SAFE_ZONES.keys()), default="douyin",
                    help="只用于竖屏成片的安全区红框（经验值，未对照平台文档）")
    ap.add_argument("--target-lufs", type=float, default=LUFS_TARGET)
    ap.add_argument("--lufs-tol", type=float, default=LUFS_TOL)
    ap.add_argument("--ir", type=pathlib.Path, help="使用同版分镜取切点，核对帧率、分辨率和实际帧数")
    ap.add_argument("--cuts", type=str, help="手动指定切点秒数，逗号分隔，如 3.5,12.2")
    ap.add_argument("--allow-high-calm", action="store_true",
                    help="放行高静止占比（calm_ratio >= 0.90 且 motion_l1_avg < 0.80 仅记警告不判 FAIL）")
    ap.add_argument("--report-only", action="store_true", help="只出报告，有 FAIL 也返回 0")
    ap.add_argument("--json", action="store_true", help="把完整报告打印到标准输出")
    args = ap.parse_args()

    try:
        return run(args)
    except InputError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2

def run(args: argparse.Namespace) -> int:
    if not args.video.is_file():
        raise InputError(f"找不到视频文件：{args.video}")
    ir = load_ir(args.ir) if args.ir else None
    source_digest = sha256_file(args.video)
    media = probe_media(args.video)  # 读不了会抛 InputError
    args.out_dir.mkdir(parents=True, exist_ok=True)
    vdur = media["video_duration_sec"] or media["duration_sec"]
    cuts, dropped_cuts = collect_cuts(args, ir, media, vdur)
    rep_path = args.out_dir / "qa_report.json"
    # 完整扫描可能耗时数分钟。复用目录时，先保证中断后不会留下上一版的 PASS。
    write_report({"status": "INCOMPLETE", "video": str(args.video), "sha256": source_digest,
                  "media": media, "evidence": {"status": "pending"}}, rep_path)

    fails: list[str] = []
    warns: list[str] = []

    audio = {"integrated_lufs": None, "true_peak_dbtp": None}
    if media["has_audio"]:
        audio = measure_audio_ebur128(args.video)

    # 内容缺陷：内建扫描每次都跑，装了 ffmpeg-skill 再加一路，取并集
    clock_fps = ir.get("fps") if ir else None
    if type(clock_fps) not in (int, float) or not math.isfinite(clock_fps) or clock_fps <= 0:
        clock_fps = None
    scan = builtin_scan(args.video, media["has_audio"], vdur, media["fps"], timeline_fps=clock_fps)
    clock = scan.get("frame_clock")
    if clock and clock["first_mismatch"] is not None:
        target = fails if clock_fps else warns
        target.append(f"显示时间相对首帧按 {clock['fps']} fps 换算，第 {clock['first_mismatch']} 帧起出现超过半帧的偏差。"
                      f"第 {clock['peak_frame']} 帧偏差最大，约 {clock['peak_offset_frames']:+.3f} 帧。核对变帧率与分镜时钟。")
    skill_dir, skill_notes = find_ffmpeg_skill()
    warns += skill_notes
    upstream = run_upstream_check(skill_dir, args.video) if skill_dir else None

    # 数值检查
    if media["width"] == 0 or media["height"] == 0:
        fails.append("无有效视频流")
    offset = stream_offset_warning(media)
    if offset:
        warns.append(offset)
    if media["av_drift_sec"] is not None and media["av_drift_sec"] > AV_DRIFT_MAX_SEC:
        fails.append(f"音画时长偏差 {media['av_drift_sec']}s 超过 {AV_DRIFT_MAX_SEC}s")
    if not media["has_audio"]:
        fails.append("成片缺少音频流")
    else:
        lufs, peak = audio["integrated_lufs"], audio["true_peak_dbtp"]
        if lufs is None:
            fails.append("量不到综合响度")
        elif abs(lufs - args.target_lufs) > args.lufs_tol:
            fails.append(f"综合响度 {lufs} LUFS，偏离目标 {args.target_lufs} ± {args.lufs_tol} LUFS")
        if peak is None:
            fails.append("量不到真峰值")
        elif peak > TRUE_PEAK_MAX_DBTP:
            fails.append(f"真峰值 {peak} dBTP，高于 {TRUE_PEAK_MAX_DBTP} dBTP")
    pf = media["pix_fmt"]
    if pf in PIX_FMT_WARN:
        warns.append(f"像素格式是 {pf}（全范围 8 位 4:2:0），多数播放器能放；要和 yuv420p 完全一致需转成 tv 范围")
    elif pf not in PIX_FMT_OK:
        fails.append(f"像素格式 {pf}，应为 yuv420p")
    ir_info = check_against_ir(ir, media, fails, warns, decoded_frames=scan["luma_frames_read"]) if ir else None

    judge_content(scan, upstream, media["has_audio"], fails, warns)

    report: dict[str, Any] = {
        # 证据图还没出，先写 INCOMPLETE（数值已有失败项则是 FAIL）；出完图再改成 PASS 或 FAIL。
        # 这样出图阶段被杀掉时，留在磁盘上的报告不会是 PASS。
        "status": "FAIL" if fails else "INCOMPLETE",
        "video": str(args.video),
        "sha256": source_digest,
        "media": media,
        "audio": audio,
        "thresholds": {
            "target_lufs": args.target_lufs, "lufs_tol": args.lufs_tol,
            "true_peak_max_dbtp": TRUE_PEAK_MAX_DBTP, "av_drift_max_sec": AV_DRIFT_MAX_SEC,
            "black_fail_sec": BLACK_FAIL_SEC, "freeze_fail_sec": FREEZE_FAIL_SEC, "silence_fail_sec": SILENCE_FAIL_SEC,
            "calm_ratio_warn": CALM_RATIO_WARN, "calm_ratio_fail": CALM_RATIO_FAIL,
            "motion_l1_avg_fail": MOTION_L1_AVG_FAIL, "allow_high_calm": args.allow_high_calm,
            "note": "黑场、静帧和静音按持续时间判断。静止占比与相邻帧差结合使用，需回看实际内容。",
        },
        "ir_check": ir_info,
        "content_defects": {
            "builtin": scan,
            "ffmpeg_skill": upstream if upstream else {"available": False, "note": "没找到 ffmpeg-skill，只用内建扫描"},
        },
        "hard_gate_fails": fails,
        "warnings": warns,
        "evidence": {"status": "pending"},
    }
    write_report(report, rep_path)  # 数值先写入文件，再出图

    try:
        report["evidence"] = build_evidence(args, media, cuts, dropped_cuts, scan["luma_spikes"], ir=ir)
    except Exception as e:  # 兜底：出图整体崩了也保住已写好的数值报告
        report["evidence"] = {"errors": [f"出图整体失败：{type(e).__name__}: {e}"]}
    ev = report["evidence"]
    if any(s["duration"] >= BLACK_FAIL_SEC for s in scan["black"]):
        warns.append("黑场按低亮度像素占比检测。请看区间复核图，核对暗底标题、图表和实际缺帧，保留原检查结论。")
    if scan["black"] or scan["frozen"]:
        strips = interval_strips(args.video, args.out_dir, scan, media["fps"], ev.setdefault("errors", []))
        if strips["shown"] or strips["skipped"]:
            ev["interval_strips"] = strips
    for err in ev.get("errors", []):
        warns.append(f"证据图：{err}")
    # 联系表和开场条是审片人必看的图，缺一张就没法审，记 FAIL；切点条、手机端拼图、闪帧条失败只是警告
    for key, name in (("contact_sheet", "联系表"), ("opening_strip", "开场条")):
        if key not in ev:
            fails.append(f"{name}没生成，审片人拿不到图，不能算通过（原因见 evidence.errors）")

    # 高静止占比拦截：防止用 2%–3% 微缩放 + 进度条绕过 freezedetect 却仍是静态 PPT
    rb_info = ev.get("rhythm_barcode")
    if isinstance(rb_info, dict) and vdur >= HIGH_CALM_MIN_DUR_SEC:
        calm = rb_info.get("calm_ratio")
        avg_m = rb_info.get("motion_l1_avg")
        if isinstance(calm, (int, float)) and isinstance(avg_m, (int, float)):
            if calm >= CALM_RATIO_FAIL and avg_m < MOTION_L1_AVG_FAIL:
                msg = (
                    f"全片静止占比过高（calm_ratio={calm:.3f} ≥ {CALM_RATIO_FAIL:.2f} 且 "
                    f"motion_l1_avg={avg_m:.2f} < {MOTION_L1_AVG_FAIL:.2f}），疑似靠微缩放/进度条绕过静帧检查的静态 PPT；"
                    "请重做分镜与画面运动，如确属刻意极简静画风格请传 --allow-high-calm 放行"
                )
                if args.allow_high_calm:
                    warns.append(f"已放行高静止占比：{msg}")
                else:
                    fails.append(msg)
            elif calm >= CALM_RATIO_WARN:
                warns.append(
                    f"全片静止占比偏高（calm_ratio={calm:.3f}，motion_l1_avg={avg_m:.2f}），请对照 rhythm-barcode.jpg 与 motion-strips 核查节奏是否呆板"
                )

    if not args.video.is_file() or sha256_file(args.video) != source_digest:
        fails.append("质检期间视频文件已被替换或移除，数值和抽帧可能来自不同版本，请用确定的文件重查")
    report["status"] = "FAIL" if fails else "PASS"
    write_report(report, rep_path)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[{report['status']}] {args.video}  报告：{rep_path}")
        print(f"  {media['width']}×{media['height']} {media['fps']}fps {pf} | {media['duration_sec']}s | "
              f"{audio['integrated_lufs']} LUFS | 真峰值 {audio['true_peak_dbtp']} dBTP")
        for f in fails:
            print(f"  FAIL: {f}")
        for w in warns:
            print(f"  WARN: {w}")
        ev = report["evidence"]
        if "interval_strips" in ev:
            print(f"  区间复核图 {len(ev['interval_strips']['shown'])} 张，位置见报告 evidence.interval_strips")
        if "cut_strips" in ev:
            cs = ev.get("contact_sheet", {}).get("frames", 0)
            ms = len(ev.get("motion_strips", {}).get("shown", []))
            rb = "有" if "rhythm_barcode" in ev else "无"
            print(f"  证据图：联系表 {cs} 帧；切点条 {len(ev['cut_strips']['shown'])}/{ev['cut_strips']['total_cuts']} 个；"
                  f"闪帧条 {len(ev['flash_strips']['shown'])}/{ev['flash_strips']['total']} 个；节奏色带 {rb}；动效轨迹条 {ms} 段")
    return 1 if (fails and not args.report_only) else 0

if __name__ == "__main__":
    sys.exit(main())
