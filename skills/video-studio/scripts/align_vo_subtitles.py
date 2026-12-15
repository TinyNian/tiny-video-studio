#!/usr/bin/env python3
"""配音时间戳对齐与短字幕生成。需要 FFmpeg 和 ffprobe，Python 只用标准库。

核心能力：
1. 对每块配音做电平标准化（loudnorm -17 LUFS），用 PCM RMS 精确测量首尾有效语音边界 [t0, t1]，
   裁切首尾静音并加 15ms/25ms 淡入淡出，同时把 TTS 返回的 words[] 时间戳严格扣减 t0 校准偏移；
2. 将展示文本（含阿拉伯数字、小数、百分比、年份）自动归一化为口语读法并与 TTS 逐字流做字符级精确对齐，
   只沿用已有时间边界。同一词只有整体时间时，不按字数均分；
3. 清理展示标点，结合停顿和语义边界切分短句。复核专名、长词与单字断行，不按字数估算时间。
4. 拼合完整 vo_full.wav，输出带 timing_source="word_aligned"、segments[]、subs[]、cues{} 的 timing.json 与标准 .srt。

用法：
  python3 ~/.agents/skills/video-studio/scripts/align_vo_subtitles.py align_manifest.json

最小清单示例（相对路径以清单所在目录为准，输入文件与输出文件不能重名）：
  {
    "fps": 30,
    "output_wav": "旁白.wav",
    "output_timing": "timing.json",
    "output_srt": "字幕.srt",
    "blocks": [{
      "id": 1, "raw_audio": "录音.mp3", "words_json": "词界.json", "norm_wav": "裁切.wav",
      "segments": [{"segId": 1, "shown": "从上面看，嘴根还向两旁铺开。"}]
    }],
    "cue_patterns": [{"key": "root", "segId": 1, "phrase": "嘴根"}]
  }

词界文件是含 words 的句子数组，也可放在顶层 subtitles 中。每个词提供 word、startTime、
endTime，时间为本块录音裁静音前的秒数。请用原始词界。触发词重复时复听脚本提示的位置。
命令成功后会替换指定的输出，复算校音稿请先换一组输出路径。
"""
from __future__ import annotations

import array
from bisect import bisect_left
from contextlib import ExitStack
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from typing import Any

# 允许保留在展示字幕中的字符之外的禁止标点（与 validate_shots.py 一致）
FORBIDDEN_SUB_PUNCT_RE = re.compile(
    r"[，。？！；：、…—–“”‘’\"'《》〈〉【】\[\]（）(),?!;:]|(?<!\d)\.(?!\d)"
)
CLAUSE_SPLIT_RE = re.compile(r"[，。？！；：…—–｜]+")
MATH_RE = re.compile(r"(?<![\d./])([0-9]+)(?:/([0-9]+)(?![\d./%])|([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))")
SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
SPOKEN_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")

# 中文自然断句偏好边界
BREAK_AFTER_CHARS = set("了着过里上下前后时中吗呢吧啊")
BREAK_BEFORE_CHARS = set("但可却而就又再还也把被在从用给并和与或跟对向让使叫成是比像")
# 绝对禁止出现在下一行开头的粘连虚词/后缀
FORBID_NEXT_START = set("的地得了着过里上下前后时中们儿者性度率感化式")
# 绝对禁止出现在上一行末尾的悬空前缀（会拆开“把这把|壶”“在|工业设计”）
FORBID_PREV_END = set("把被在从向对给跟和与或及这那每各一两三四五六七八九十几半整全很挺最极更太不没非的")

DIGITS = "零一二三四五六七八九"


def visual_len(text: str) -> float:
    return sum(0.55 if re.match(r"[\x00-\xff·]", ch) else 1.0 for ch in text)


def int_to_zh(n: int) -> str:
    if n == 0:
        return "零"
    if n < 0:
        return "负" + int_to_zh(-n)
    units = [("", 1), ("十", 10), ("百", 100), ("千", 1000)]

    def section(num: int) -> str:
        res = ""
        zero_flag = False
        for idx in range(3, -1, -1):
            u_char, u_val = units[idx]
            d = (num // u_val) % 10
            if d == 0:
                if res and not zero_flag:
                    zero_flag = True
            else:
                if zero_flag:
                    res += "零"
                    zero_flag = False
                if d == 1 and idx == 1 and not res:
                    res += "十"
                else:
                    res += DIGITS[d] + u_char
        return res

    parts = []
    if n >= 100000000:
        parts.append(section(n // 100000000) + "亿")
        n %= 100000000
        if 0 < n < 10000000:
            parts.append("零")
    if n >= 10000:
        parts.append(section(n // 10000) + "万")
        n %= 10000
        if 0 < n < 1000:
            parts.append("零")
    if n > 0:
        parts.append(section(n))
    return "".join(parts)


def num_token_to_spoken(token: str, after_char: str = "") -> str:
    """把展示文本中的数字/百分比/年份转为近似口语汉字序列（仅供字符对齐用）。"""
    if token.endswith("%"):
        return "百分之" + num_token_to_spoken(token[:-1], "")
    if "." in token:
        a, b = token.split(".", 1)
        a_zh = int_to_zh(int(a)) if a.isdigit() else a
        b_zh = "".join(DIGITS[int(c)] if c.isdigit() else c for c in b)
        return f"{a_zh}点{b_zh}"
    if token.isdigit():
        # 四位年份（如 1948年 / 2015年）常逐位读
        if len(token) == 4 and after_char == "年" and (token.startswith("1") or token.startswith("2")):
            return "".join(DIGITS[int(c)] for c in token)
        return int_to_zh(int(token))
    return token


def math_reading(token):
    """只处理整数分数和带上标的整数幂，整项共用实测时间。其他读法由人核对。"""
    base = int_to_zh(int(token[1]))
    if token[2]:
        if not int(token[2]):
            raise ValueError(f"请核对分母或斜杠的含义：{token[0]}")
        return int_to_zh(int(token[2])) + "分之" + base
    return base + "的" + int_to_zh(int(token[3].translate(SUPERSCRIPT))) + "次方"


def norm_align_char(ch: str) -> str:
    """对齐时把等价口语变体归一（如 两/二、大小写）。"""
    if ch == "两":
        return "二"
    return ch.lower()


def build_shown_spoken_map(shown: str, tts: str = "") -> tuple[str, list[int]]:
    """将 shown 转为用于对齐的口语字符流，并返回每个口语字符对应的 shown 原下标。"""
    spoken_chars: list[str] = []
    orig_indices: list[int] = []
    i = 0
    n = len(shown)
    num_re = re.compile(r"\d+(?:\.\d+)?%?")
    while i < n:
        formula = MATH_RE.match(shown, i)
        if formula:
            reading = math_reading(formula)
            spoken_chars.extend(reading)
            orig_indices.extend([i] * len(reading))
            i = formula.end()
            continue
        m = num_re.match(shown, i)
        if m:
            tok = m.group(0)
            nxt = shown[m.end():].lstrip()[:1]
            zh = num_token_to_spoken(tok, nxt)
            # 同一个数字可保留原始数字，或采用配音实际说出的读法。
            pos = len(spoken_chars)
            raw = "".join(SPOKEN_CHAR_RE.findall(tok))
            if tts.startswith(raw, pos):
                zh = raw
            elif nxt == "年" and tok.isdigit() and tts.startswith(int_to_zh(int(tok)), pos):
                zh = int_to_zh(int(tok))
            elif tok.endswith("%") and re.search(r"\d%\s*[到至]\s*$", shown[:i]):
                # “8%到15%”也可连读成“百分之八到十五”。
                short = zh.removeprefix("百分之")
                if tts.startswith(short, pos):
                    zh = short
            # 仅映射显示下标，时间一律来自实测词界。
            tok_len = len(tok)
            zh_len = max(1, len(zh))
            for k, c in enumerate(zh):
                if SPOKEN_CHAR_RE.match(c):
                    spoken_chars.append(norm_align_char(c))
                    mapped_idx = i + min(tok_len - 1, int(k * tok_len / zh_len))
                    orig_indices.append(mapped_idx)
            i = m.end()
            continue
        ch = shown[i]
        if SPOKEN_CHAR_RE.match(ch):
            spoken_chars.append(norm_align_char(ch))
            orig_indices.append(i)
        i += 1
    return "".join(spoken_chars), orig_indices


def flatten_tts_words(word_data: Any, t0_offset: float, max_dur: float) -> list[tuple[str, float, float]]:
    """展开豆包 TTS 返回的 subtitles/words JSON 为 [(norm_char, start, end), ...] 并扣减 t0。"""
    sentences = word_data.get("subtitles", []) if isinstance(word_data, dict) else word_data
    tokens: list[tuple[str, float, float]] = []
    for sent in sentences or []:
        if not isinstance(sent, dict):
            continue
        for w in sent.get("words") or []:
            wt = str(w.get("word", ""))
            chars = SPOKEN_CHAR_RE.findall(MATH_RE.sub(math_reading, wt))
            if not chars:
                continue
            try:
                start, end = float(w["startTime"]), float(w["endTime"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"「{wt}」缺少有效起止时间") from exc
            if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end):
                raise ValueError(f"「{wt}」时间异常：{start} 到 {end}")
            st, ed = [min(max_dur, max(0., t - t0_offset)) for t in (start, end)]
            for ch in chars:
                tokens.append((norm_align_char(ch), st, ed))
    return tokens


def detect_speech_bounds(wav_path: pathlib.Path, threshold_db: float = -45.0, pad_start: float = 0.035,
                         pad_end: float = 0.055, *, activity=None) -> tuple[float, float]:
    """用 10ms RMS 窗口精确检测单声道 16-bit WAV 的有效人声起止秒 [t0, t1]。"""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    samples = array.array("h")
    samples.frombytes(raw)
    if nch > 1:
        samples = samples[::nch]
    total_dur = len(samples) / sr
    win = max(1, int(sr * 0.01))
    thresh_amp = 32768.0 * (10.0 ** (threshold_db / 20.0))

    first_active = None
    last_active = None
    for pos in range(0, len(samples), win):
        chunk = samples[pos : pos + win]
        if not chunk:
            continue
        rms = math.sqrt(sum(x * x for x in chunk) / len(chunk))
        if rms >= thresh_amp:
            if first_active is None:
                first_active = pos / sr
            if activity is not None:
                start = activity.pop()[0] if activity and last_active == pos / sr else pos / sr
                activity.append((start, (pos + len(chunk)) / sr))
            last_active = (pos + len(chunk)) / sr

    if first_active is None or last_active is None:
        return 0.0, total_dur
    t0 = max(0.0, first_active - pad_start)
    t1 = min(total_dur, last_active + pad_end)
    if t1 <= t0 + 0.05:
        return 0.0, total_dur
    return round(t0, 4), round(t1, 4)


def unmarked_audio(tokens, activity, trim_start, vo_start):
    """找两字之间与前后发音分离的声音。只给复听线索，不能靠能量认字。"""
    gaps = {}
    for left, right in zip(tokens, tokens[1:]):
        # 和裁切时留的首尾余量一致，排除连读的尾音。
        start = trim_start + left[2] + .035
        stop = trim_start + right[1] - .055
        if start >= stop:
            continue
        i, j = bisect_left(activity, (start,)), bisect_left(activity, (stop,))
        runs = [(a, b) for a, b in activity[i:j] if b <= stop]
        if runs:
            a, b = max(runs, key=lambda span: span[1] - span[0])
            gaps[round(vo_start + left[2], 3)] = (round(vo_start + a - trim_start, 3),
                                                  round(vo_start + b - trim_start, 3))
    return gaps


def probe_duration(path: pathlib.Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def align_char_times(shown_text: str, tts_tokens: list[tuple[str, float, float]], block_dur: float) -> list[tuple[float, float]]:
    """为 shown_text 中的每个字符分配精确对齐的 (start, end) 秒（相对当前块起点）。"""
    n = len(shown_text)
    if n == 0:
        return []
    if not tts_tokens or not any(ed > st for _, st, ed in tts_tokens):
        raise ValueError("缺少有效的配音时间戳，无法按字对齐")
    tts_str = "".join(t[0] for t in tts_tokens)
    shown_spoken, orig_idx = build_shown_spoken_map(shown_text, tts_str)
    if shown_spoken != tts_str:
        i = next((i for i, (a, b) in enumerate(zip(shown_spoken, tts_str)) if a != b),
                 min(len(shown_spoken), len(tts_str)))
        raise ValueError(f"第 {i + 1} 个口播字起不一致：展示读法「{shown_spoken[i:i+14]}」，"
                         f"配音「{tts_str[i:i+14]}」。核对稿件版本与数字读法，不能按字数补时间。")
    sp_times = []
    for ch, st, ed in tts_tokens:
        if not (0 <= st <= ed <= block_dur) or (sp_times and st < sp_times[-1][0]):
            raise ValueError(f"「{ch}」时间倒退或超出音频：{st} 到 {ed}")
        sp_times.append((st, ed))

    # 聚合回 shown 原字符坐标（多音节数字取最小 start 与最大 end）
    char_times: list[tuple[float, float] | None] = [None] * n
    for sp_i, o_i in enumerate(orig_idx):
        st, ed = sp_times[sp_i]
        prev = char_times[o_i]
        if prev is None:
            char_times[o_i] = (st, ed)
        else:
            char_times[o_i] = (min(prev[0], st), max(prev[1], ed))

    # 分数的展示顺序与读法相反，上标会展开为多个音节。整项沿用同一组实测起止。
    for formula in MATH_RE.finditer(shown_text):
        start, end = formula.span()
        if char_times[start] is not None and not any(char_times[start+1:end]):
            char_times[start:end] = [char_times[start]] * (end - start)

    # 给标点/空白补齐邻近时间戳
    last_t = 0.0
    for i in range(n):
        if char_times[i] is not None:
            last_t = char_times[i][1]  # type: ignore[index]
        else:
            # 找后面最近的已知点
            nxt_t = last_t
            for j in range(i + 1, n):
                if char_times[j] is not None:
                    nxt_t = char_times[j][0]  # type: ignore[index]
                    break
            char_times[i] = (last_t, max(last_t, nxt_t))

    return [(round(v[0], 4), round(v[1], 4)) for v in char_times]  # type: ignore[index]


def strip_forbidden_punct(text: str) -> str:
    """去除所有禁止展示标点，并把多余空白压为单空格。"""
    # 顿号在短词并列中换空格更自然（如 2、3毫米 -> 2 3毫米 或 嘴把），但避免产生首尾空格
    s = text.replace("、", " ")
    s = FORBIDDEN_SUB_PUNCT_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def choose_semantic_split(
    span_text: str,
    span_times: list[tuple[float, float]],
    target_width: float,
    hard_width: float,
) -> int:
    """为一个过长无标点短句挑选最佳语义/气口断点下标（返回左半段长度）。"""
    n = len(span_text)
    # 目标在左侧视觉宽度落在 [4.5, hard_width - 1.0] 范围内打分
    best_idx = -1
    best_score = -1e9

    # 同一个词可能只给了一对起止时间。不能拆成两条字幕，再凭空把这个词的时间平分。
    def breaks_token(idx: int) -> bool:
        if idx <= 0 or idx >= n:
            return False
        left, right = idx - 1, idx
        while left >= 0 and span_text[left].isspace():
            left -= 1
        while right < n and span_text[right].isspace():
            right += 1
        if left >= 0 and right < n and span_times[left][1] > span_times[right][0]:
            return True
        a, b = span_text[idx - 1], span_text[idx]
        return bool(re.match(r"[A-Za-z0-9.%/-]", a) and re.match(r"[A-Za-z0-9.%/-]", b))

    total_v = visual_len(span_text)
    ideal_v = min(target_width, max(6.0, total_v * 0.52))

    for idx in range(2, n - 1):
        if breaks_token(idx):
            continue
        left = span_text[:idx].strip()
        right = span_text[idx:].strip()
        lv, rv = visual_len(left), visual_len(right)
        if lv < 3.0 or lv > hard_width or rv < 2.0:
            continue

        score = 0.0
        prev_ch = span_text[idx - 1]
        next_ch = span_text[idx]
        # 1. 空格边界（原顿号/短停顿）最高优
        if prev_ch == " " or next_ch == " ":
            score += 5.0
        # 2. 真实语音气口停顿（说话人换气处天然符合语义逻辑）
        gap = span_times[idx][0] - span_times[idx - 1][1]
        if gap >= 0.06:
            score += min(6.5, gap * 30.0)
        # 3. 强语义语法约束：严禁“的/了/里”领头，严禁“把/这/在/的”悬空断尾
        if next_ch in FORBID_NEXT_START:
            score -= 8.0
        if prev_ch in FORBID_PREV_END:
            score -= 6.5
        # 保护“把这把|壶”“一根|直筒”等量词+名词组合
        if idx >= 2 and span_text[idx - 2] in "这那一两三四五每" and prev_ch in "把个只根件张条道刀段块种座套":
            score -= 8.0
        # 4. 语义虚词边界加分
        if prev_ch in BREAK_AFTER_CHARS:
            score += 2.6
        if next_ch in BREAK_BEFORE_CHARS:
            score += 2.8
        # 5. 长度均衡惩罚（贴近理想字宽）
        score -= abs(lv - ideal_v) * 0.35
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx != -1:
        return best_idx

    # 兜底：在不超过 hard_width 的最大不拆数字位置断开
    cur_v = 0.0
    cut = 0
    for idx, ch in enumerate(span_text):
        cur_v += 0.55 if re.match(r"[\x00-\xff·]", ch) else 1.0
        if cur_v > hard_width:
            break
        if not breaks_token(idx + 1):
            cut = idx + 1
    if not cut:
        raise ValueError(f"「{span_text[:32]}」在单行宽度内没有可用词界，请复核展示写法或提供更细的时间戳")
    return min(n - 1, cut)


def split_segment_to_clean_subs(
    seg_shown: str,
    seg_char_times: list[tuple[float, float]],
    seg_id: int,
    vo_start: float,
    target_width: float,
    hard_width: float,
) -> list[dict[str, Any]]:
    """把一段带标点的展示文本，按标点+真实语音气口+语义边界切成无标点短句字幕。"""
    raw_spans: list[tuple[int, int]] = []
    pos = 0
    for m in CLAUSE_SPLIT_RE.finditer(seg_shown):
        if m.start() > pos:
            raw_spans.append((pos, m.start()))
        pos = m.end()
    if pos < len(seg_shown):
        raw_spans.append((pos, len(seg_shown)))

    def emit_clean_chunk(a: int, b: int) -> list[dict[str, Any]]:
        # 过滤掉 chunk 里的禁止标点字符，同时保留每个留存字符的真实时间戳
        kept_chars: list[str] = []
        kept_times: list[tuple[float, float]] = []
        for idx in range(a, b):
            ch = seg_shown[idx]
            if ch == "、":
                kept_chars.append(" ")
                kept_times.append(seg_char_times[idx])
                continue
            if ch == "." and idx > a and idx + 1 < b and seg_shown[idx - 1].isdigit() and seg_shown[idx + 1].isdigit():
                kept_chars.append(ch)
                kept_times.append(seg_char_times[idx])
                continue
            if FORBIDDEN_SUB_PUNCT_RE.match(ch):
                continue
            kept_chars.append(ch)
            kept_times.append(seg_char_times[idx])

        # 去首尾空格
        while kept_chars and kept_chars[0].isspace():
            kept_chars.pop(0)
            kept_times.pop(0)
        while kept_chars and kept_chars[-1].isspace():
            kept_chars.pop()
            kept_times.pop()
        if not kept_chars:
            return []

        # 压缩连续空格
        norm_c: list[str] = []
        norm_t: list[tuple[float, float]] = []
        for ch, tm in zip(kept_chars, kept_times):
            if ch == " " and norm_c and norm_c[-1] == " ":
                continue
            norm_c.append(ch)
            norm_t.append(tm)

        text = "".join(norm_c)
        if visual_len(text) <= hard_width:
            st = round(vo_start + norm_t[0][0], 3)
            ed = round(vo_start + max(norm_t[0][0] + 0.12, norm_t[-1][1]), 3)
            return [{"start": st, "end": ed, "text": text, "segId": seg_id}]

        # 递归按真实语音气口与语义切短
        out: list[dict[str, Any]] = []
        rem_c = norm_c
        rem_t = norm_t
        while rem_c:
            rem_txt = "".join(rem_c)
            if visual_len(rem_txt) <= hard_width:
                st = round(vo_start + rem_t[0][0], 3)
                ed = round(vo_start + max(rem_t[0][0] + 0.12, rem_t[-1][1]), 3)
                out.append({"start": st, "end": ed, "text": rem_txt.strip(), "segId": seg_id})
                break
            cut = choose_semantic_split(rem_txt, rem_t, target_width, hard_width)
            lc, lt = rem_c[:cut], rem_t[:cut]
            while lc and lc[-1].isspace():
                lc.pop()
                lt.pop()
            if lc:
                st = round(vo_start + lt[0][0], 3)
                ed = round(vo_start + max(lt[0][0] + 0.12, lt[-1][1]), 3)
                out.append({"start": st, "end": ed, "text": "".join(lc), "segId": seg_id})
            rem_c, rem_t = rem_c[cut:], rem_t[cut:]
            while rem_c and rem_c[0].isspace():
                rem_c.pop(0)
                rem_t.pop(0)
        return out

    subs: list[dict[str, Any]] = []
    for a, b in raw_spans:
        subs.extend(emit_clean_chunk(a, b))

    # 合并短碎片时仍须满足本项目的宽度上限。
    merged: list[dict[str, Any]] = []
    i = 0
    while i < len(subs):
        cur = subs[i]
        if (
            i + 1 < len(subs)
            and visual_len(cur["text"]) <= 3.5
            and visual_len(cur["text"] + " " + subs[i + 1]["text"]) <= min(12.0, hard_width)
            and (subs[i + 1]["start"] - cur["end"]) < 0.22
        ):
            nxt = subs[i + 1]
            merged.append({
                "start": cur["start"],
                "end": nxt["end"],
                "text": f"{cur['text']} {nxt['text']}",
                "segId": seg_id,
            })
            i += 2
        else:
            merged.append(cur)
            i += 1
    return merged


def fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, rem = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def cue_offsets(patterns, texts):
    """同一段的词条按原文完整分句时，用上下文区分重词。稀疏词表不假定顺序。"""
    offsets = {}
    grouped = {}
    for cp in patterns:
        key, phrase, sid = cp["key"], cp["phrase"], int(cp["segId"])
        if not isinstance(key, str) or not key.strip() or key in offsets:
            raise ValueError(f"触发词键名为空或重复：{key!r}")
        if sid not in texts or not phrase.strip() or phrase not in texts[sid]:
            raise ValueError(f"第 {sid} 段找不到触发词 {key}「{phrase}」")
        offsets[key] = texts[sid].index(phrase)
        grouped.setdefault(sid, []).append((key, phrase))
    for sid, items in grouped.items():
        text = texts[sid]
        # 只有整组短语沿原文依次覆盖全部口播字，才用顺序替换首次匹配。
        cursor = 0
        ordered = {}
        for key, phrase in items:
            pos = text.find(phrase, cursor)
            if pos < 0 or SPOKEN_CHAR_RE.search(text[cursor:pos]):
                break
            ordered[key] = pos
            cursor = pos + len(phrase)
        if len(ordered) == len(items) and not SPOKEN_CHAR_RE.search(text[cursor:]):
            offsets.update(ordered)
            continue
        for key, phrase in items:
            matches = [m.start() for m in re.finditer(f"(?={re.escape(phrase)})", text)]
            if len(matches) > 1:
                print(f"[WARN] 第 {sid} 段 {key}「{phrase}」有多个位置 {matches}，"
                      "沿用首次位置，绑定前请用上下文确认或补全分句。", file=sys.stderr)
    return offsets


def file_version(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def restore_output(path, backup, installed):
    if file_version(path) != installed:
        return  # 保留另一进程在替换之后写入的版本
    if backup is None:
        path.unlink()
    else:
        backup.replace(path)


def process_manifest(manifest_path: pathlib.Path) -> int:
    cfg = json.loads(manifest_path.read_text(encoding="utf-8"))
    base_dir = manifest_path.resolve().parent
    sources = {manifest_path.resolve()}
    targets = [(cfg, "output_wav"), (cfg, "output_timing")]
    if cfg.get("output_srt"):
        targets.append((cfg, "output_srt"))
    for block in cfg["blocks"]:
        sources.update((base_dir / block[key]).resolve() for key in ("raw_audio", "words_json"))
        targets.append((block, "norm_wav"))
    # 校音或对齐失败时保留原有整套结果。临时文件放在对应输出目录下，避免跨盘替换。
    with ExitStack() as stack:
        folders = {}
        outputs = {}
        for data, key in targets:
            dest = (base_dir / data[key]).resolve()
            if dest in sources or dest in outputs or (dest.exists() and not dest.is_file()):
                raise ValueError(f"输出与输入、其他输出或已有目录冲突：{dest}")
            parent = dest.parent
            if parent not in folders:
                parent.mkdir(exist_ok=True, parents=True)
                folders[parent] = pathlib.Path(stack.enter_context(tempfile.TemporaryDirectory(dir=parent)))
            stage = folders[parent] / f"track-{len(outputs)}{dest.suffix}"
            outputs[dest] = stage
            data[key] = str(stage)
        before = {path: file_version(path) for path in sources.union(outputs)}
        summary = _build_tracks(cfg, base_dir)
        for path, version in before.items():
            if file_version(path) != version:
                raise RuntimeError(f"对齐期间文件发生变化，未替换本轮输出：{path}")
        for dest, stage in outputs.items():
            if not stage.is_file() or not stage.stat().st_size:
                raise RuntimeError(f"缺少有效输出：{dest}")
        # 字幕、时钟、分块和总轨须来自同一次处理。某一项替换失败时撤回已经替换的项。
        with ExitStack() as rollback:
            for dest, stage in outputs.items():
                backup = None
                if before[dest] is not None:
                    backup = stage.with_name(stage.name + ".previous")
                    shutil.copy2(dest, backup)
                if file_version(dest) != before[dest]:
                    raise RuntimeError(f"输出已被修改，停止替换：{dest}")
                installed = file_version(stage)
                stage.replace(dest)
                rollback.callback(restore_output, dest, backup, installed)
            rollback.pop_all()
    print(summary)
    return 0


def _build_tracks(cfg, base_dir):

    def res_path(p: str) -> pathlib.Path:
        pp = pathlib.Path(p)
        return pp if pp.is_absolute() else (base_dir / pp)

    fps = float(cfg.get("fps", 30))
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("fps 必须为有限正数")
    if fps.is_integer():
        fps = int(fps)
    lead_in = float(cfg.get("lead_in", 0.15))
    outro_tail = float(cfg.get("outro_tail", 4.2))
    target_w = float(cfg.get("max_sub_width", 14.0))
    hard_w = float(cfg.get("hard_sub_width", 16.0))

    texts = {}
    for block in cfg["blocks"]:
        for seg in block["segments"]:
            sid = int(seg["segId"])
            if sid in texts or not seg["shown"].strip():
                raise ValueError(f"段号 {sid} 重复或展示文本为空")
            texts[sid] = seg["shown"].strip()
    positions = cue_offsets(cfg.get("cue_patterns") or [], texts)

    cur = lead_in
    blocks_out: list[dict[str, Any]] = []
    wav_list: list[tuple[float, pathlib.Path]] = []
    seg_char_index: dict[int, tuple[str, list[tuple[float, float]], float]] = {}
    unmarked = {}

    for blk in cfg["blocks"]:
        bid = blk["id"]
        title = blk.get("title", f"block_{bid}")
        raw_audio = res_path(blk["raw_audio"])
        words_json = res_path(blk["words_json"])
        norm_wav = res_path(blk["norm_wav"])
        norm_wav.parent.mkdir(parents=True, exist_ok=True)
        gap_after = float(blk.get("gap_after", 0.55))

        # 1. 先做电平标准化转 48kHz 单声道临时 WAV，再精测 [t0, t1] 裁切静音并留淡入淡出
        tmp_full = norm_wav.with_suffix(".full_norm.wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", str(raw_audio),
                "-af", "loudnorm=I=-17:TP=-2:LRA=8",
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp_full),
            ],
            check=True,
        )
        activity = []
        t0, t1 = detect_speech_bounds(tmp_full, activity=activity)
        dur_trim = max(0.1, round(t1 - t0, 4))
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", str(tmp_full),
                "-ss", f"{t0:.4f}", "-to", f"{t1:.4f}",
                "-af", f"afade=t=in:st=0:d=0.015,afade=t=out:st={max(0.01, dur_trim - 0.025):.4f}:d=0.025",
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(norm_wav),
            ],
            check=True,
        )
        tmp_full.unlink(missing_ok=True)
        dur = probe_duration(norm_wav)

        # 2. 解析豆包字级时间戳并扣减精确 t0 偏移
        word_data = json.loads(words_json.read_text(encoding="utf-8"))
        tts_tokens = flatten_tts_words(word_data, t0_offset=t0, max_dur=dur)
        if not tts_tokens:
            raise RuntimeError(f"Block {bid} 的 {words_json} 未包含有效 words 时间戳。")

        # 3. 拼合本块全部段的 shown 文本，一次性与本块完整逐字流精确对齐
        segs = blk["segments"]
        joined_shown = ""
        seg_ranges: list[tuple[int, int, int, str]] = []
        for s in segs:
            s_txt = s["shown"].strip()
            a = len(joined_shown)
            joined_shown += s_txt
            b = len(joined_shown)
            seg_ranges.append((int(s["segId"]), a, b, s_txt))

        try:
            all_char_times = align_char_times(joined_shown, tts_tokens, dur)
        except ValueError as exc:
            raise ValueError(f"配音块 {bid}：{exc}") from exc
        vo_start = round(cur, 3)
        vo_end = round(cur + dur, 3)
        unmarked.update(unmarked_audio(tts_tokens, activity, t0, vo_start))

        seg_timings: list[dict[str, Any]] = []
        subs_all: list[dict[str, Any]] = []
        for sid, a, b, s_txt in seg_ranges:
            s_times = all_char_times[a:b]
            seg_char_index[sid] = (s_txt, s_times, vo_start)
            s_start = round(vo_start + s_times[0][0], 3)
            s_end = round(vo_start + s_times[-1][1], 3)
            seg_timings.append({
                "segId": sid,
                "start": s_start,
                "end": s_end,
                "startFrame": int(round(s_start * fps)),
                "endFrame": int(round(s_end * fps)),
                "shown": s_txt,
            })
            subs_all.extend(
                split_segment_to_clean_subs(s_txt, s_times, sid, vo_start, target_w, hard_w)
            )

        # 标点或人工分段也可能切进同一个配音词。不能拿两个时间的中点冒充词界。
        for prev, cur_sub in zip(subs_all, subs_all[1:]):
            if cur_sub["start"] >= prev["end"]:
                continue
            boundary = cur_sub["start"]
            if boundary <= prev["start"] or any(
                round(vo_start + st, 3) < boundary < round(vo_start + ed, 3)
                for _, st, ed in tts_tokens
            ):
                raise ValueError(f"配音块 {bid} 的「{prev['text']}」与「{cur_sub['text']}」共用词界，"
                                 "请调整断句或补充更细的配音时间戳")
            # 仅展示时长延伸到了下一句，从下一句实际开始的位置收住。
            prev["end"] = boundary

        blocks_out.append({
            "id": bid,
            "title": title,
            "segIds": [int(s["segId"]) for s in segs],
            "voStart": vo_start,
            "voEnd": vo_end,
            "duration": round(dur, 3),
            "trimOffsetT0": round(t0, 4),
            "gapAfter": gap_after,
            "segments": seg_timings,
            "subs": subs_all,
        })
        wav_list.append((vo_start, norm_wav))
        cur = vo_end + gap_after

    narration_end = round(cur, 3)
    refs_start = narration_end
    total_dur = round(narration_end + outro_tail, 3)
    total_frames = int(round(total_dur * fps))

    # 4. 精确提取所有关键词 Cue 帧号
    cues_out: dict[str, dict[str, Any]] = {}
    for cp in cfg.get("cue_patterns") or []:
        key = cp["key"]
        sid = int(cp["segId"])
        phrase = cp["phrase"]
        _, s_times, v_st = seg_char_index[sid]
        pos = positions[key]
        st_sec = round(v_st + s_times[pos][0], 3)
        ed_sec = round(v_st + s_times[pos + len(phrase) - 1][1], 3)
        gap = unmarked.get(ed_sec)
        if gap and gap[1] - gap[0] >= ed_sec - st_sec:
            print(f"[WARN] 复听 {key}「{phrase}」：标注 {st_sec:.3f}–{ed_sec:.3f}s，"
                  f"后续字间空档 {gap[0]:.3f}–{gap[1]:.3f}s 仍有独立声音。未自动改帧。", file=sys.stderr)
        cues_out[key] = {
            "segId": sid,
            "phrase": phrase,
            "time": st_sec,
            "endTime": ed_sec,
            "frame": int(round(st_sec * fps)),
            "endFrame": int(round(ed_sec * fps)),
        }

    # 5. 拼出完整 vo_full.wav
    out_wav = res_path(cfg["output_wav"])
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    inputs = ["-f", "lavfi", "-t", f"{total_dur:.3f}", "-i", "anullsrc=r=48000:cl=mono"]
    fparts = []
    labels = ["[0:a]"]
    for idx, (st, wp) in enumerate(wav_list, start=1):
        inputs += ["-i", str(wp)]
        ms = int(round(st * 1000))
        fparts.append(f"[{idx}:a]adelay={ms}|{ms}[a{idx}]")
        labels.append(f"[a{idx}]")
    fparts.append("".join(labels) + f"amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0[vo]")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(fparts), "-map", "[vo]", "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )

    # 6. 内置自检（零标点、<= hard_w、时间递增）
    all_subs = [s for b in blocks_out for s in b["subs"]]
    for s in all_subs:
        if FORBIDDEN_SUB_PUNCT_RE.search(s["text"]):
            raise RuntimeError(f"自检失败：字幕仍含禁止标点「{s['text']}」")
        if visual_len(s["text"]) > hard_w + 0.5:
            raise RuntimeError(f"自检失败：字幕超长「{s['text']}」({visual_len(s['text']):.1f}字)")
        if s["end"] <= s["start"]:
            raise RuntimeError(f"自检失败：字幕时间非法 {s}")

    # 7. 输出 timing.json 与标准 .srt
    timing_obj = {
        "fps": fps,
        "timing_source": "word_aligned",
        "speaker": cfg.get("speaker", ""),
        "speechRate": cfg.get("speech_rate", 0),
        "narrationEnd": narration_end,
        "refsStart": refs_start,
        "totalDuration": total_dur,
        "totalFrames": total_frames,
        "cues": cues_out,
        "blocks": blocks_out,
    }
    out_timing = res_path(cfg["output_timing"])
    out_timing.write_text(json.dumps(timing_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    if cfg.get("output_srt"):
        out_srt = res_path(cfg["output_srt"])
        srt_lines = []
        for idx, s in enumerate(all_subs, start=1):
            srt_lines.append(f"{idx}\n{fmt_srt_time(s['start'])} --> {fmt_srt_time(s['end'])}\n{s['text']}\n")
        out_srt.write_text("\n".join(srt_lines), encoding="utf-8")

    max_v = max((visual_len(s["text"]) for s in all_subs), default=0.0)
    avg_v = sum(visual_len(s["text"]) for s in all_subs) / max(1, len(all_subs))
    return (
        f"[PASS] 字级时间戳对齐完成 | 块数 {len(blocks_out)} | 字幕 {len(all_subs)} 条 "
        f"(均值 {avg_v:.1f} 字, 最长 {max_v:.1f} 字, 零标点) | Cues {len(cues_out)} 个 | "
        f"总长 {total_dur:.3f}s ({total_frames} 帧)"
    )


def main() -> int:
    if sys.argv[1:] in (["--help"], ["-h"]):
        print(__doc__)
        return 0
    if len(sys.argv) != 2:
        print("用法：python3 align_vo_subtitles.py <align_manifest.json>", file=sys.stderr)
        return 2
    manifest = pathlib.Path(sys.argv[1])
    if not manifest.exists():
        print(f"[ERROR] 找不到清单文件：{manifest}", file=sys.stderr)
        return 2
    try:
        return process_manifest(manifest)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
