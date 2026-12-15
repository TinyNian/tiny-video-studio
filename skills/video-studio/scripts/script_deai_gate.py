#!/usr/bin/env python3
"""
video-studio 中文口播稿门禁（零第三方依赖）。命令在视频项目目录下执行：

  python3 ~/.agents/skills/video-studio/scripts/script_deai_gate.py <子命令> …

子命令：
  lint   单稿检查（AI 腔、禁词、无出处断言、破折号、数字写法、句长和气口）
         lint 稿件.md [--track spoken|shown] [--voice voice.md] [--rate 4.5]
                      [--clean-watermarks] [--report-only] [--json]
  diff   改稿前后对比（修改率、因果连词、数字和专名、否定极性、归属前缀、新注入的禁词）
         diff --before 原稿.md --after 改稿.md [--track spoken|shown] [--voice voice.md]
                                              [--report-only] [--json]
  hook   开场钩子候选的硬检（字数、估算时长、禁词），每行一条候选，只出通过与否，不打分
         hook --candidates hooks.txt [--rate 4.5] [--voice voice.md]
                                     [--min-chars 7] [--max-chars 13] [--report-only] [--json]

稿件格式：纯正文 Markdown，或表头含“配音文本”“字幕文本”两列的 Markdown 表格。
--track spoken（默认）读配音文本列，--track shown 读字幕文本列。纯正文没有分轨，
两个轨道读同一份正文，只是规则不同：口播轨查阿拉伯数字，字幕轨查破折号。

退出码：发现 FAIL 返回 1；加 --report-only 时恒返回 0；参数或输入文件有误返回 2。
"""
from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import re
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

# --------------------------------------------------------------------------
# 词表
# --------------------------------------------------------------------------

# 隐藏零宽字符与双向控制符
INVISIBLE_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u202a-\u202e\u2066-\u2069]")

# 通用禁词：助手腔、总结套话、大厂黑话、营销惊叹词。命中判 FAIL。
# 各项目自己的禁词不放这里，写进项目 voice.md 的“禁用”小节，用 --voice 读取。
HARD_CLICHES = [
    "综上所述", "总而言之", "值得注意的是", "需要指出的是", "让我们拭目以待",
    "归根结底", "毫无疑问", "不言而喻", "显而易见", "换句话说",
    "不可否认的是", "不得不说的是", "众所周知",
    "赋能", "全链路打通",
    "降维打击", "细思极恐", "直接封神", "狠狠拿捏",
    "值得我们深思", "很多人没意识到", "这背后隐藏着",
]

# 字面用法也常见的词，命中只给警告。
SOFT_CLICHES = [
    "被看见",        # “第一次被看见”这类字面说法很常见
    "抓手",          # 机械抓手是字面义
    "王炸",          # 斗地主的字面义
    "在这一背景下", "在此背景下",  # 讲历史时是正常连接语
]

# 开场钩子额外禁词（沿用旧版打分里扣分的寒暄词和营销词），只在 hook 子命令里查。
HOOK_EXTRA_BANNED = ["大家好", "欢迎来到", "今天聊", "今天我们聊", "震撼", "惊呆", "必看", "全网"]

# 经典二分对照与翻译腔壳
CONTRAST_SHELL_PATTERNS = [
    (r"不是[^，。！？；\n]{1,24}而是", "「不是X而是Y」二分对照壳"),
    (r"与其说[^，。！？；\n]{1,24}不如说", "「与其说…不如说…」对照壳"),
    (r"恰恰是", "「恰恰是」套路强调"),
    (r"反而是", "「反而是」套路转折"),
    (r"从某种意义上说", "「从某种意义上说」模糊垫词"),
    (r"不仅[^，。！？；\n]{1,24}更重要的?是", "「不仅…更重要的是」递进套路"),
]

# 结尾升华尾声指纹（只查最后两句）
ENDING_ELEVATION_PATTERNS = [
    r"(真正的)?意义在于", r"终将成为", r"开启了?新[的]?篇章",
    r"照亮了", r"让我们一起", r"这正是.*的真谛", r"未来已来",
    r"值得每一个人深思", r"这就是.*的终极答案",
]

# 空洞放大副词和态度垫词
EMPTY_AMPLIFIERS = [
    "极其", "格外", "深刻地", "显著地", "真正意义上", "极大程度", "前所未有地",
    "不可或缺", "至关重要", "不难发现",
]

# 弱归属前缀：没有出处的“据说”式说法
WEAK_ATTRIBUTION_RE = re.compile(
    r"(研究表明|研究显示|研究发现|专家认为|专家指出|业内认为|据统计|数据显示|调查显示|很多人觉得|有观点认为)"
)
# 出处线索：书名号，或带“年”字的四位年份（阿拉伯数字或汉字读法）。单独的四位数不算。
SOURCE_RE = re.compile(r"《|(?<!\d)(?:1\d{3}|20\d{2})\s?年|[零〇一二三四五六七八九]{4}年")

# 否定词。“不”和“没”单字也算，先把不表示否定的固定词遮掉。
NEG_WORDS = [
    "并非", "绝非", "决非", "毫无", "并无", "绝无", "别无", "无法", "无从", "无需", "无须",
    "无力", "未必", "未曾", "尚未", "仍未", "难以",
]
NEG_NOT_NEGATION = [
    "不过", "不仅", "不但", "不管", "不论", "不如", "不同", "不断", "不少", "不免", "不妨",
    "不禁", "不由自主", "不由", "不愧", "不外", "不光", "不只", "不止", "不然", "不料", "不久",
    "不已", "不屑", "不凡", "不错", "不可思议", "不可或缺", "不言而喻", "不知不觉",
    "不约而同", "不亦乐乎", "不得了", "不得已", "没错",
]
NEG_DOUBLE = ["不得不", "不能不", "不会不", "不可不", "没有不", "无不", "莫不", "未尝不", "未必不", "不是不"]
NEG_RE = re.compile("|".join(NEG_WORDS) + r"|不|(?<![淹沉埋湮覆出吞隐])没|未(?![来知免名])")

# 情态词、程度词、断言词：变化只给警告
MODALITY_WORDS = [
    "可能", "大概", "也许", "或许", "约", "大约", "左右",
    "至少", "至多", "最多", "最少", "未必", "不一定", "几乎",
    "必须", "应当", "需要", "只能", "只有", "仅", "目前", "尚未", "还没",
]
DEGREE_WORDS = [
    "非常", "十分", "特别", "极其", "极为", "格外", "相当", "比较", "稍微", "有点", "略微",
    "更加", "越来越", "很",
]
ASSERT_WORDS = ["一定", "必然", "肯定", "绝对", "总是", "永远", "必定", "完全"]
SOFT_CHANGE_WORDS = sorted(set(MODALITY_WORDS + DEGREE_WORDS + ASSERT_WORDS), key=len, reverse=True)

CAUSAL_CONJUNCTIONS = ["因为", "所以", "如果", "只要", "但是", "不过", "虽然", "否则", "除非"]

HOOK_MAX_SEC = 3.0          # 开场首句估算时长上限（秒）
CLAUSE_MAX_CHARS = 28       # 单个气口字数上限（警告级）
CHANGE_RATE_WARN = 0.30
CHANGE_RATE_ABORT = 0.50
BODY_MIN_SHARE = 0.30       # 取到的正文至少占文件汉字总数的三成
POLARITY_MIN_SIM = 0.60     # 句对相似度达到这个值，才把否定词奇偶变化判为 FAIL
ALIGN_MIN_SIM = 0.35        # 情态词比较时的句对对齐下限

TRACK_HEADERS = {"spoken": "配音文本", "shown": "字幕文本"}
TRACK_LABEL = {"spoken": "口播轨", "shown": "字幕轨"}

# --------------------------------------------------------------------------
# 读稿：纯正文和表格
# --------------------------------------------------------------------------

def count_zh_chars(s: str) -> int:
    """字数口径：汉字、字母、数字，不含标点。"""
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", s))

def count_cjk(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))

def split_sentences(text: str) -> list[str]:
    """按中文句末标点与换行切句。"""
    chunks = re.split(r"(?<=[。！？!?])\s*|\n+", text)
    return [c.strip() for c in chunks if c.strip() and count_zh_chars(c) > 0]

def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")

def _strip_front_and_code(text: str) -> str:
    s = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    return re.sub(r"```.*?```", "", s, flags=re.S)

def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells = re.split(r"(?<!\\)\|", s)
    return [c.replace("\\|", "|").strip() for c in cells]

def _clean_cell(cell: str) -> str:
    cell = re.sub(r"<br\s*/?>", "\n", cell, flags=re.I)
    return re.sub(r"\*\*|__", "", cell).strip()

def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c != "")

def parse_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """取出文中所有 Markdown 表格：（表头单元格, 数据行）。"""
    tables: list[tuple[list[str], list[list[str]]]] = []
    block: list[str] = []
    for raw in text.splitlines() + [""]:
        if raw.strip().startswith("|"):
            block.append(raw)
            continue
        if block:
            rows = [_split_row(x) for x in block]
            header, rest = rows[0], rows[1:]
            rest = [r for r in rest if not _is_separator(r)]
            tables.append((header, rest))
            block = []
    return tables

def _plain_body(s: str) -> str:
    lines = []
    for raw in s.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#") or line.startswith("|") or re.match(r"^[-*]{3,}$", line):
            continue
        line = re.sub(r"^>\s*", "", line)
        line = re.sub(r"^[-*]\s+", "", line)
        lines.append(line)
    return "\n".join(lines)

def load_body(text: str, track: str) -> tuple[str, dict[str, Any]]:
    """从稿件取出指定轨道的正文。返回（正文, 说明）；说明里的 problem 非空表示取稿有问题。"""
    s0 = _normalize(INVISIBLE_CHARS_RE.sub("", text))
    s = _strip_front_and_code(s0)
    file_zh = count_cjk(s0)
    head_name = TRACK_HEADERS[track]
    tables = parse_tables(s)
    dual = [t for t in tables if any(h in c for c in t[0] for h in TRACK_HEADERS.values())]

    meta: dict[str, Any] = {"format": "plain", "problem": None}
    if dual:
        meta["format"] = "table"
        parts: list[str] = []
        found = False
        for header, rows in dual:
            idx = next((i for i, c in enumerate(header) if head_name in c), None)
            if idx is None:
                continue
            found = True
            for row in rows:
                if idx < len(row):
                    cell = _clean_cell(row[idx])
                    if count_zh_chars(cell) > 0:
                        parts.append(cell)
        body = "\n".join(parts)
        if not found:
            meta["problem"] = f"稿件里的表格没有表头含「{head_name}」的列，读不到{TRACK_LABEL[track]}。"
    else:
        body = _plain_body(s)

    body_zh = count_cjk(body)
    meta["body_cjk"] = body_zh
    meta["file_cjk"] = file_zh
    if meta["problem"] is None:
        if body_zh == 0:
            meta["problem"] = (
                "没有读到正文（0 字）。若稿子在表格里，表头需含「配音文本」「字幕文本」两列；"
                "否则请改成纯正文 Markdown。"
            )
        elif file_zh and body_zh < BODY_MIN_SHARE * file_zh:
            meta["problem"] = (
                f"只读到 {body_zh} 个汉字，不到文件汉字总数 {file_zh} 的三成。"
                "可能是表格没被识别（表头需含「配音文本」「字幕文本」两列），"
                "或文件里非口播内容太多；把口播稿单独放一个文件再检查。"
            )
    return body, meta

# --------------------------------------------------------------------------
# voice.md：个人放行词和项目禁词
# --------------------------------------------------------------------------

class Voice:
    """voice.md 里读出的放行词（保留小节）和项目禁词（禁用小节）。"""

    def __init__(self, keep: list[str] | None = None, ban: list[str] | None = None,
                 notes: list[str] | None = None, path: str = ""):
        self.keep = keep or []
        self.ban = ban or []
        self.notes = notes or []
        self.path = path
        self._keep_res = [_phrase_re(p) for p in self.keep]
        self._ban_res = [(p, _phrase_re(p)) for p in self.ban]

    def mask(self, text: str) -> str:
        """把放行词遮成 □，之后的禁词检查就看不到它们。"""
        for rx in self._keep_res:
            text = rx.sub(lambda m: "□" * len(m.group(0)), text)
        return text

    def banned_hits(self, masked: str) -> list[str]:
        hits: list[str] = []
        for p, rx in self._ban_res:
            hits.extend([p] * len(rx.findall(masked)))
        return hits

def _phrase_re(phrase: str) -> re.Pattern[str]:
    """「不是…而是」这样带省略号的写法当作两段之间隔着少量字的模式。"""
    parts = [x for x in re.split(r"…+|\.{3,}|⋯+", phrase) if x.strip()]
    if len(parts) > 1:
        return re.compile(r"[^。！？\n]{0,30}?".join(re.escape(x.strip()) for x in parts))
    return re.compile(re.escape(phrase))

def load_voice(path: pathlib.Path | None) -> Voice:
    if path is None:
        return Voice()
    text = _normalize(path.read_text(encoding="utf-8"))
    keep: list[str] = []
    ban: list[str] = []
    notes: list[str] = []
    stack: list[tuple[int, str | None]] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level, title = len(m.group(1)), m.group(2)
            while stack and stack[-1][0] >= level:
                stack.pop()
            has_keep, has_ban = "保留" in title, "禁用" in title
            if has_keep and has_ban:
                notes.append(f"voice.md 标题「{title.strip()}」同时含“保留”和“禁用”，这一节没有读取。")
                kind: str | None = "skip"
            else:
                kind = "keep" if has_keep else ("ban" if has_ban else None)
            stack.append((level, kind))
            continue
        kind = next((k for _, k in reversed(stack) if k is not None), None)
        if kind in ("keep", "ban"):
            for p in re.findall(r"「([^」]+)」", line):
                p = p.strip()
                if p:
                    (keep if kind == "keep" else ban).append(p)
    return Voice(keep=sorted(set(keep)), ban=sorted(set(ban)), notes=notes, path=str(path))

# --------------------------------------------------------------------------
# 数字归一：汉字数字和阿拉伯数字比较前先变成同一写法
# --------------------------------------------------------------------------

CN_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_CH = "零〇一二两三四五六七八九十百千万亿"
_CN_NUM = rf"[{_CN_CH}]+(?:点[零〇一二两三四五六七八九]+)?"
CN_RE = re.compile(
    rf"百分之(?P<p>{_CN_NUM})|(?P<fd>{_CN_NUM})分之(?P<fn>{_CN_NUM})|(?P<n>{_CN_NUM})"
)
# 量词和单位。值为 1 的“一”配泛用量词（一个、一种、一次）不当事实。
_MEASURE = ["年", "月", "日", "天", "周", "岁", "世纪", "秒", "毫秒", "分钟", "小时", "钟头", "米", "厘米", "毫米",
            "公里", "千米", "英里", "里", "丈", "尺", "度", "摄氏度", "吨", "克", "公斤", "千克", "斤", "元",
            "光年", "瓦", "伏", "安", "焦", "赫兹", "帕", "亩", "公顷", "升", "毫升", "平方", "立方"]
_MULTIPLE = ["倍", "次", "回", "成"]
_CLASSIFIER = ["个", "位", "名", "只", "条", "块", "颗", "片", "种", "道", "层", "重", "级", "批", "座", "根", "支",
               "件", "项", "台", "家", "辆", "架", "篇", "页", "章", "期", "段", "行", "步", "场", "轮", "圈",
               "遍", "趟", "番", "口", "枚", "粒", "滴", "团", "股", "队", "组", "套", "类", "门", "派", "代",
               "届", "笔", "首", "幅", "张", "面", "扇", "盏", "把", "份", "副", "对", "双", "所", "间", "栋"]
_UNIT_GROUP = {u: "measure" for u in _MEASURE}
_UNIT_GROUP.update({u: "multiple" for u in _MULTIPLE})
_UNIT_GROUP.update({u: "classifier" for u in _CLASSIFIER})
UNIT_RE = re.compile("|".join(sorted(map(re.escape, _UNIT_GROUP), key=len, reverse=True)))
AR_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?([%％])?(?:\s?(万|亿))?")

def _parse_small(s: str) -> int | None:
    """解析万以下的汉字数：三百二十七、一千六百、十一、一百零五、三百五。"""
    total, num, last_unit, zero = 0, None, 0, False
    for ch in s:
        if ch in "零〇":
            zero = True
        elif ch in CN_DIG:
            if num is not None:
                return None
            num = CN_DIG[ch]
        elif ch in CN_UNIT:
            if num is None:
                if ch == "十" and total == 0 and last_unit == 0 and not zero:
                    num = 1
                else:
                    return None
            total += num * CN_UNIT[ch]
            num, last_unit, zero = None, CN_UNIT[ch], False
        else:
            return None
    if num is not None:
        total += num * last_unit // 10 if (last_unit >= 100 and not zero) else num
    return total

def _parse_cn_int(s: str) -> int | None:
    if not s:
        return None
    if all(c in CN_DIG for c in s):                 # 逐位读法：二零零六
        if len(s) == 1:
            return CN_DIG[s]
        if len(s) >= 3 or any(c in "零〇" for c in s):
            return int("".join(str(CN_DIG[c]) for c in s))
        return None
    if s in ("百", "千"):                            # 百里、千里：调用方要求后面带单位
        return CN_UNIT[s]
    total = 0
    if "亿" in s:
        head, s = s.split("亿", 1)
        h = _parse_cn_int(head)
        if h is None:
            return None
        total += h * 10 ** 8
        if not s:
            return total
    if "万" in s:
        head, s = s.split("万", 1)
        h = _parse_small(head) if head else None
        if h is None:
            return None
        total += h * 10 ** 4
        if not s:
            return total
    small = _parse_small(s)
    return None if small is None else total + small

def _cn_to_decimal(tok: str) -> Decimal | None:
    if "点" in tok:
        ip, fp = tok.split("点", 1)
        n = _parse_cn_int(ip)
        if n is None or not fp or any(c not in CN_DIG for c in fp):
            return None
        return Decimal(f"{n}." + "".join(str(CN_DIG[c]) for c in fp))
    n = _parse_cn_int(tok)
    return None if n is None else Decimal(n)

def _fmt(d: Decimal) -> str:
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")

def normalize_numbers(text: str) -> set[str]:
    """把文中的数字写法归一：一千六百年、1600 年、1,600 都得 1600；百分之九十九点五得 99.5%。"""
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    out: set[str] = set()
    # 整项比较，避免把 1/2 与 2/1 都记作 {1, 2}，或漏掉 10³⁴ 的指数。
    from align_vo_subtitles import MATH_RE, SUPERSCRIPT

    def formula(m):
        if m[2]:
            out.add(f"{m[1]}/{m[2]}")
        else:
            out.add(f"{m[1]}^{int(m[3].translate(SUPERSCRIPT))}")
        return " "

    def spoken_power(m):
        parts = [int(n) if n.isascii() else _parse_cn_int(n) for n in (m[1], m[3])]
        if None in parts:
            return m[0]
        out.add(f"{parts[0]}^{'-' if m[2] else ''}{parts[1]}")
        return " "

    # 只为改稿保真判断做等值比较。实际配音读法仍须逐词核对。
    text = re.sub(rf"(?<![.\d{_CN_CH}])[1一]\s*后面\s*([0-9]+|[{_CN_CH}]+)\s*个\s*[0零](?![\d{_CN_CH}])",
                  r"10的\1次方", text)
    text = MATH_RE.sub(formula, text)
    text = re.sub(rf"(?<![.\d])([0-9]+|[{_CN_CH}]+)\s*的\s*(负?)([0-9]+|[{_CN_CH}]+)\s*次方",
                  spoken_power, text)
    for m in AR_RE.finditer(text):
        try:
            d = Decimal(m.group(1).replace(",", "") + (m.group(2) or ""))
        except InvalidOperation:
            continue
        if m.group(4):
            d *= 10 ** 4 if m.group(4) == "万" else 10 ** 8
        out.add(_fmt(d) + ("%" if m.group(3) else ""))
    for m in CN_RE.finditer(text):
        if m.group("p"):
            d = _cn_to_decimal(m.group("p"))
            if d is not None:
                out.add(_fmt(d) + "%")
            continue
        if m.group("fd"):
            a, b = _cn_to_decimal(m.group("fd")), _cn_to_decimal(m.group("fn"))
            if a and b is not None:
                out.add(f"{_fmt(b)}/{_fmt(a)}")
            continue
        tok = m.group("n")
        start, end = m.start("n"), m.end("n")
        if start > 0 and text[start - 1] in "第几数":     # 第三、几百、数十：序数和约数不算事实
            continue
        if text[end:end + 1] == "几":                      # 十几个
            continue
        d = _cn_to_decimal(tok)
        if d is None:
            continue
        if "点" in tok:
            out.add(_fmt(d))
            continue
        pos = end + 1 if text[end:end + 1] in ("多", "余", "来") else end
        um = UNIT_RE.match(text, pos)
        if not um:
            # 不带量词的汉字数字：至少 3 个字且数值不小于 100 才算（三百二十七），千万、一五一十这类不算
            if len(tok) >= 3 and d >= 100:
                out.add(_fmt(d))
            continue
        group = _UNIT_GROUP[um.group(0)]
        if d == 1 and group != "measure":
            continue
        out.add(_fmt(d))
    return out

def extract_facts(text: str) -> set[str]:
    """抽取数字（归一后）和书名号、引号内的专名，用于改稿保真比较。"""
    quoted = set(re.findall(r"[《「“]([^》」”]{2,18})[》」”]", text))
    return normalize_numbers(text) | quoted

# --------------------------------------------------------------------------
# lint：每条发现带上它所在的句子，diff 才能区分原稿既有和新增
# --------------------------------------------------------------------------

Item = tuple[tuple[str, ...], str]   # （涉及的句子, 命中内容）

def _mask_all(s: str, voice: Voice) -> str:
    return voice.mask(s)

def _labels(items: list[Item], limit: int = 8) -> list[str]:
    cnt = Counter(label for _, label in items)
    return [f"{k}×{v}" if v > 1 else k for k, v in list(cnt.items())[:limit]]

def _finding(rule: str, level: str, items: list[Item], msg: Any, **extra: Any) -> dict[str, Any]:
    """msg 可以是字符串，也可以是按命中项重新生成文案的函数（diff 把命中项拆成新增和原稿既有两批时要用）。"""
    fn = msg if callable(msg) else (lambda _it, m=msg: m)
    d: dict[str, Any] = {"rule": rule, "level": level, "count": len(items), "_items": items,
                         "_msg_fn": fn, "msg": fn(items)}
    d.update(extra)
    return d

def lint_findings(body: str, track: str, rate: float, voice: Voice) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    sentences = split_sentences(body)
    masked = [_mask_all(s, voice) for s in sentences]
    total_chars = max(1, count_zh_chars(body))
    out: list[dict[str, Any]] = []

    # 破折号：字幕轨 ——、—、–、-- 都算；口播轨的“——”是给 TTS 的停顿标记，不算
    dash_items: list[Item] = []
    pause_marks = 0
    for s in sentences:
        for m in re.findall(r"—+|–+|-{2,}", s):
            if track == "spoken" and m == "——":
                pause_marks += 1
                continue
            dash_items.append(((s,), m))
    if dash_items:
        if track == "shown":
            msg = lambda it: f"字幕轨出现 {len(it)} 处破折号（——、—、–、-- 都算），改用逗号、句号或冒号。"
        else:
            msg = lambda it: f"口播轨出现 {len(it)} 处单个破折号或连字符（只有“——”可作 TTS 停顿标记），改掉。"
        out.append(_finding("em_dash_ban", "FAIL", dash_items, msg))

    # 通用禁词
    hard: list[Item] = []
    soft: list[Item] = []
    for s, ms in zip(sentences, masked):
        for p in HARD_CLICHES:
            hard.extend([((s,), p)] * ms.count(p))
        for p in SOFT_CLICHES:
            soft.extend([((s,), p)] * ms.count(p))
    if hard:
        out.append(_finding("hard_ai_cliches", "FAIL", hard, lambda it: f"命中禁用套话：{', '.join(_labels(it))}。"))
    if soft:
        out.append(_finding("soft_cliches", "WARN", soft,
                            lambda it: f"命中字面用法也常见的词：{', '.join(_labels(it))}，确实是套话再改，字面义就保留。"))

    # 项目禁词（voice.md 禁用小节）
    proj: list[Item] = []
    for s, ms in zip(sentences, masked):
        proj.extend([((s,), p) for p in voice.banned_hits(ms)])
    if proj:
        out.append(_finding("project_banned_words", "FAIL", proj,
                            lambda it: f"命中本项目禁词（来自 voice.md）：{', '.join(_labels(it))}。"))

    # 无出处断言：同一句里没有书名号，也没有带“年”字的四位年份
    weak: list[Item] = []
    for s, ms in zip(sentences, masked):
        hits = WEAK_ATTRIBUTION_RE.findall(ms)
        if hits and not SOURCE_RE.search(s):
            weak.extend([((s,), h) for h in hits])
    if weak:
        out.append(_finding("unsourced_attribution", "FAIL", weak,
                            lambda it: f"同一句里没有书名号，也没有带“年”字的四位年份，却用了无出处的说法：{', '.join(_labels(it))}。"
                                       "补出处，或删掉这句。"))

    # 二分对照与翻译腔壳
    contrast: list[Item] = []
    for s, ms in zip(sentences, masked):
        for pat, label in CONTRAST_SHELL_PATTERNS:
            contrast.extend([((s,), label)] * len(re.findall(pat, ms)))
    if contrast:
        if len(contrast) >= 2 or total_chars < 400:
            out.append(_finding("contrast_shell_cluster", "FAIL", contrast,
                                lambda it: f"命中 {len(it)} 处二分对照或套路转折壳，直接陈述事实或正确结论。"))
        else:
            out.append(_finding("contrast_shell_single", "WARN", contrast, "命中 1 处对照套路壳，看能不能直说。"))

    # 结尾升华（只查最后两句）
    tail = sentences[-2:]
    tail_masked = " ".join(masked[-2:])
    if tail and any(re.search(p, tail_masked) for p in ENDING_ELEVATION_PATTERNS):
        out.append(_finding("ending_elevation_slop", "FAIL", [(tuple(tail), tail[-1][:24])],
                            f"结尾有升华或鸡汤尾声的特征（末句：{tail[-1][:40]}），话讲清楚就停。"))

    # 空洞放大词成簇
    amp: list[Item] = []
    for s, ms in zip(sentences, masked):
        amp.extend([((s,), w) for w in EMPTY_AMPLIFIERS if w in ms])
    if len({lab for _, lab in amp}) >= 2:
        out.append(_finding("empty_amplifiers", "WARN", amp,
                            lambda it: f"出现多处只表态度不增信息的修饰词：{', '.join(_labels(it))}，删掉或换成具体数字。"))

    # 口播节拍
    est_total_sec = round(total_chars / rate, 1)
    if sentences:
        hook_chars = count_zh_chars(sentences[0])
        hook_sec = round(hook_chars / rate, 2)
        if hook_sec > HOOK_MAX_SEC:
            out.append(_finding("hook_too_long", "WARN", [((sentences[0],), sentences[0][:20])],
                                f"开场首句约 {hook_sec}s（{hook_chars} 字），超过 {HOOK_MAX_SEC:g} 秒，"
                                f"压到 {int(HOOK_MAX_SEC * rate)} 字以内。"))
    lens = [count_zh_chars(s) for s in sentences]
    run_len = 1
    for i in range(1, len(lens)):
        if abs(lens[i] - lens[i - 1]) <= 3 and lens[i] >= 10:
            run_len += 1
            if run_len == 4:
                out.append(_finding("metronome_equal_length_run", "WARN",
                                    [(tuple(sentences[i - 3:i + 1]), f"第 {i - 2}–{i + 1} 句")],
                                    f"第 {i - 2}–{i + 1} 句连续 4 句长度相近（字数 {lens[i - 3:i + 1]}），合并或拆开其中一句。",
                                    lengths=lens[i - 3:i + 1]))
        else:
            run_len = 1

    # 单个气口过长且嵌套多个“的”
    long_clause: list[Item] = []
    for idx, s in enumerate(sentences, 1):
        for cl in (c.strip() for c in re.split(r"[，,；;：:]", s) if c.strip()):
            if count_zh_chars(cl) > CLAUSE_MAX_CHARS and cl.count("的") >= 2:
                long_clause.append(((s,), f"第 {idx} 句：{cl[:24]}…"))
    if long_clause:
        out.append(_finding("long_nested_clause", "WARN", long_clause,
                            lambda it: f"{len(it)} 个气口超过 {CLAUSE_MAX_CHARS} 字且含多个「的」，口播会拗口："
                                       + "；".join(lab for _, lab in it[:3])))

    # 口播轨：阿拉伯数字
    if track == "spoken":
        digits: list[Item] = []
        for s in sentences:
            digits.extend([((s,), d) for d in re.findall(r"\d+(?:\.\d+)?", s)])
        if digits:
            out.append(_finding("spoken_bare_digits", "FAIL", digits,
                                lambda it: f"口播轨含 {len(it)} 处阿拉伯数字（{', '.join(lab for _, lab in it[:5])}），"
                                           "改成汉字读法，免得配音和字级时间轴错位。"))

    # 供“大纲测试”用：每段首句
    para_leads = [
        split_sentences(p)[0][:36]
        for p in re.split(r"\n\s*\n+|\n", body)
        if split_sentences(p)
    ][:8]
    stats = {
        "total_chars": count_zh_chars(body),
        "sentence_count": len(sentences),
        "est_duration_sec": est_total_sec,
        "speech_rate_cps": rate,
        "paragraph_leads_for_outline_test": para_leads,
    }
    if track == "spoken":
        stats["tts_pause_marks"] = pause_marks
    return out, stats

def _render(f: dict[str, Any], items: list[Item] | None = None, legacy: bool = False,
            level: str | None = None) -> dict[str, Any]:
    d = {k: v for k, v in f.items() if k not in ("_items", "_msg_fn")}
    if items is not None:
        d["count"] = len(items)
        d["msg"] = f["_msg_fn"](items)
    if level:
        d["level"] = level
    d["hits"] = _labels(items if items is not None else f["_items"])
    if legacy:
        d["legacy"] = True
        d["msg"] = "（原稿既有）" + d["msg"]
    return d

def track_warnings(text: str) -> list[dict[str, Any]]:
    """对照一张表里的两轨。只查读法是否相容，不能断言双方事实相同或实际发音正确。"""
    from align_vo_subtitles import build_shown_spoken_map

    raw = _strip_front_and_code(_normalize(INVISIBLE_CHARS_RE.sub("", text)))
    warnings = []
    for tab, (headers, rows) in enumerate(parse_tables(raw), 1):
        cols = [next((i for i, cell in enumerate(headers) if label in cell), None)
                for label in TRACK_HEADERS.values()]
        if all(i is None for i in cols):
            continue
        if None in cols or cols[0] == cols[1]:
            warnings.append({"rule": "track_columns", "msg": f"第 {tab} 张表没有两列独立的配音和字幕文本。"})
            continue
        for n, row in enumerate(rows, 1):
            a, b = [_clean_cell(row[j]) if j < len(row) else "" for j in cols]
            where = f"第 {tab} 张表第 {n} 行正文"
            if not a or not b:
                warnings.append({"rule": "track_cell", "msg": f"{where} 缺配音或字幕，请核对是否有意留空。"})
                continue
            try:
                spoken = build_shown_spoken_map(a)[0]
                shown = build_shown_spoken_map(b, spoken)[0]
            except ValueError as e:
                warnings.append({"rule": "track_reading", "msg": f"{where} 无法核对读法，{e}"})
                continue
            if spoken != shown:
                pos = next((i for i, pair in enumerate(zip(spoken, shown)) if pair[0] != pair[1]),
                           min(len(spoken), len(shown)))
                span = slice(max(0, pos-8), pos+15)
                warnings.append({"rule": "track_reading", "msg": f"{where}，从第 {pos+1} 个口播字起读法不同。"
                                 f"配音「{spoken[span]}」，字幕读法「{shown[span]}」。核对原意和词界。"})
    return warnings

def run_lint(text: str, rate: float = 4.5, track: str = "spoken", voice: Voice | None = None,
             *, compare_tracks: bool = False) -> dict[str, Any]:
    voice = voice or Voice()
    raw_invisibles = INVISIBLE_CHARS_RE.findall(text)
    body, meta = load_body(text, track)
    findings, stats = lint_findings(body, track, rate, voice)
    stats.update({"track": track, "source_format": meta["format"],
                  "body_cjk_chars": meta["body_cjk"], "file_cjk_chars": meta["file_cjk"]})

    fails: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []
    if raw_invisibles:
        fails.append({"rule": "invisible_watermark_chars", "count": len(raw_invisibles),
                      "msg": f"检测到 {len(raw_invisibles)} 个隐形零宽或双向控制字符，运行 --clean-watermarks 清除。"})
    if meta["problem"]:
        # 没读对正文，其余检查结果没有意义，只报这一条
        fails.insert(0, {"rule": "body_extraction", "msg": meta["problem"]})
        return {"status": "FAIL", "stats": stats, "fails": fails, "warns": warns}
    if compare_tracks:
        if meta["format"] == "table":
            warns.extend(track_warnings(text))
        else:
            warns.append({"rule": "track_columns", "msg": "纯正文没有独立配音和字幕列，未进行双轨对照。"})
    for f in findings:
        (fails if f["level"] == "FAIL" else warns).append(_render(f))
    for n in voice.notes:
        warns.append({"rule": "voice_file", "msg": n})
    return {"status": "FAIL" if fails else ("WARN" if warns else "PASS"),
            "stats": stats, "fails": fails, "warns": warns}

# --------------------------------------------------------------------------
# diff：改稿保真
# --------------------------------------------------------------------------

def count_negations(s: str) -> int:
    for w in sorted(NEG_NOT_NEGATION + NEG_DOUBLE, key=len, reverse=True):
        s = s.replace(w, "□" * len(w))
    return len(NEG_RE.findall(s))

def _best_match(bs: str, a_sents: list[str]) -> tuple[str, float]:
    best, best_sim = "", 0.0
    sm = difflib.SequenceMatcher(None)
    sm.set_seq2(bs)
    for x in a_sents:
        if x == bs:
            return x, 1.0
        sm.set_seq1(x)
        if sm.real_quick_ratio() <= best_sim or sm.quick_ratio() <= best_sim:
            continue
        r = sm.ratio()
        if r > best_sim:
            best, best_sim = x, r
    return best, best_sim

def edit_context(before: str, after: str, track: str) -> str:
    """按原顺序连读改动前后各一句。整句删除时也能看到失去的证据。"""
    old, new = [split_sentences(load_body(text, track)[0]) for text in (before, after)]
    lines = []
    for group in difflib.SequenceMatcher(None, old, new, autojunk=False).get_grouped_opcodes(1):
        lines.append(f"原稿第 {group[0][1]+1} 句起，改稿第 {group[0][3]+1} 句起")
        for tag, i, j, k, l in group:
            if tag == "equal":
                lines.extend("  " + s for s in old[i:j])
            else:
                lines.extend("- " + s for s in old[i:j])
                lines.extend("+ " + s for s in new[k:l])
    return "\n".join(lines)

def context_warnings(old: list[str], new: list[str], shared_facts: set[str]) -> list[dict[str, Any]]:
    """定位全文词表不变、局部归属却可能变化的地方。保留原句供复核，不断言改错。"""
    warnings = []
    replacements = {}
    for tag, i, j, k, l in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        for index, (a, b) in enumerate(zip(old[i:j], new[k:l]), i+1):
            if j-i != l-k:
                break  # 拆并句缺少一一对应关系，改用上下文逐句读。
            moved = (extract_facts(a) ^ extract_facts(b)) & shared_facts
            if moved:
                warnings.append({"rule": "fact_context_changed",
                                 "msg": f"原稿第 {index} 句的数字或专名在全文仍有，所在句变了："
                                        f"{'、'.join(sorted(moved))}。核对指向的对象。"})
            for op, p, q, r, s in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
                if op == "replace":
                    left, right = a[p:q], b[r:s]
                    if left.isalnum() and right.isalnum():
                        if (right, left) in replacements:
                            prev = replacements[right, left]
                            warnings.append({"rule": "fragment_exchange",
                                             "msg": f"原稿第 {prev}、{index} 句中「{left}」与「{right}」"
                                                    "互换，核对人物、动作或方向是否仍相符。"})
                        replacements[left, right] = index
    return warnings

def source_changes(before: str, after: str) -> list[dict[str, Any]]:
    pattern = re.compile(r"(?:按|据|根据|按照)[^，。！？；\n]{2,32}?(?:的说法|记载|所述|的介绍|的记录)(?=[，。；])")
    removed = sorted(set(pattern.findall(before)) - set(pattern.findall(after)))
    if not removed:
        return []
    return [{"rule": "source_context_changed",
             "msg": "原稿的出处表述发生变化，请确认转述和结论仍分得清：" + "、".join(removed[:5])}]

def run_diff(before_text: str, after_text: str, track: str = "spoken", voice: Voice | None = None) -> dict[str, Any]:
    """改稿前后保真检查（不调用任何模型）。"""
    voice = voice or Voice()
    b_clean, b_meta = load_body(before_text, track)
    a_clean, a_meta = load_body(after_text, track)

    fails: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []

    problems = [(n, m["problem"]) for n, m in (("原稿", b_meta), ("改稿", a_meta)) if m["problem"]]
    if problems:
        for name, p in problems:
            fails.append({"rule": "body_extraction", "msg": f"{name}：{p}"})
        return {"status": "FAIL", "change_rate": None, "diff_fails": fails, "diff_warns": warns,
                "after_lint": {"status": "FAIL", "stats": {}, "fails": [], "warns": []}}

    # 轴 1：字符修改率
    ratio = difflib.SequenceMatcher(None, b_clean, a_clean).ratio()
    change_rate = round(1.0 - ratio, 4)
    if change_rate > CHANGE_RATE_ABORT:
        fails.append({"rule": "change_rate_abort", "change_rate": change_rate,
                      "msg": f"字符修改率 {change_rate * 100:.1f}%，超过 {CHANGE_RATE_ABORT * 100:.0f}% 上限，拒收。"})
    elif change_rate > CHANGE_RATE_WARN:
        warns.append({"rule": "change_rate_high", "change_rate": change_rate,
                      "msg": f"字符修改率 {change_rate * 100:.1f}%，超过 {CHANGE_RATE_WARN * 100:.0f}%，确认没有洗掉作者原来的说法。"})

    # 轴 2：因果和转折连词保留度
    b_causal = sum(b_clean.count(w) for w in CAUSAL_CONJUNCTIONS)
    a_causal = sum(a_clean.count(w) for w in CAUSAL_CONJUNCTIONS)
    if b_causal >= 4 and a_causal < b_causal * 0.4:
        warns.append({"rule": "anti_annihilation_causal", "before": b_causal, "after": a_causal,
                      "msg": f"因果和转折连词从 {b_causal} 处降到 {a_causal} 处，删掉超过六成，检查逻辑有没有断。"})

    # 轴 3：数字和专名
    b_facts = extract_facts(b_clean)
    a_facts = extract_facts(a_clean)
    lost_facts = sorted(b_facts - a_facts)
    added_facts = sorted(a_facts - b_facts)
    if lost_facts:
        fails.append({"rule": "fact_loss", "lost": lost_facts[:12],
                      "msg": f"改稿里原稿的数字或专名没了（数字已按汉字和阿拉伯写法归一）：{', '.join(lost_facts[:8])}。"})
    if added_facts:
        warns.append({"rule": "fact_injection", "added": added_facts[:12],
                      "msg": f"改稿新增了原稿没有的数字或专名：{', '.join(added_facts[:8])}，核对是不是凭空加的。"})

    # 轴 4：逐句对齐，比较否定极性（FAIL）和情态、程度词（WARN）
    b_sents = split_sentences(b_clean)
    a_sents = split_sentences(a_clean)
    warns.extend(context_warnings(b_sents, a_sents, b_facts & a_facts))
    warns.extend(source_changes(b_clean, a_clean))
    polarity: list[dict[str, Any]] = []
    softchg: list[dict[str, Any]] = []
    for idx, bs in enumerate(b_sents, 1):
        best, sim = _best_match(bs, a_sents)
        if best == bs or sim < ALIGN_MIN_SIM:
            continue
        b_neg, a_neg = count_negations(bs), count_negations(best)
        if sim >= POLARITY_MIN_SIM and (b_neg % 2) != (a_neg % 2):
            polarity.append({"sentence_index": idx, "before": bs[:36], "after": best[:36],
                             "neg_before": b_neg, "neg_after": a_neg})
        b_words = {w for w in SOFT_CHANGE_WORDS if w in bs}
        a_words = {w for w in SOFT_CHANGE_WORDS if w in best}
        if b_words != a_words:
            softchg.append({"sentence_index": idx, "lost": sorted(b_words - a_words),
                            "gained": sorted(a_words - b_words), "before": bs[:32], "after": best[:32]})
    if polarity:
        fails.append({"rule": "polarity_flip", "details": polarity[:5],
                      "msg": f"{len(polarity)} 处对齐句的否定词增删后意思翻了，"
                             f"例：{polarity[0]['before']} → {polarity[0]['after']}"})
    if softchg:
        c0 = softchg[0]
        shift = "、".join(filter(None, ["去掉「" + "、".join(c0["lost"]) + "」" if c0["lost"] else "",
                                        "换成「" + "、".join(c0["gained"]) + "」" if c0["gained"] else ""]))
        warns.append({"rule": "modality_change", "details": softchg[:5],
                      "msg": f"{len(softchg)} 处对齐句的情态词或程度词变了（可能、大概、非常、很、一定这类），"
                             f"语气可能变强或变弱，例：{c0['before']} → {c0['after']}（{shift}），核对是不是原意。"})

    # 轴 5：弱归属前缀被删，且没有补出处线索
    b_weak = len(WEAK_ATTRIBUTION_RE.findall(voice.mask(b_clean)))
    a_weak = len(WEAK_ATTRIBUTION_RE.findall(voice.mask(a_clean)))
    if b_weak > a_weak and len(SOURCE_RE.findall(a_clean)) <= len(SOURCE_RE.findall(b_clean)):
        fails.append({"rule": "attribution_stripping", "before_count": b_weak, "after_count": a_weak,
                      "msg": "原稿有「研究表明、据统计」这类无出处的说法，改稿删掉了前缀，却没有补书名号或带“年”字的四位年份，"
                             "等于把一句没出处的话改成了裸事实。"})

    # 改稿全文再查一遍，但只有新增或改动过的句子才判 FAIL；原稿原样保留的句子只给警告
    before_set = set(b_sents)
    findings, a_stats = lint_findings(a_clean, track, 4.5, voice)
    lint_fails: list[dict[str, Any]] = []
    lint_warns: list[dict[str, Any]] = []
    for f in findings:
        new = [it for it in f["_items"] if not all(s in before_set for s in it[0])]
        old = [it for it in f["_items"] if all(s in before_set for s in it[0])]
        if new:
            (lint_fails if f["level"] == "FAIL" else lint_warns).append(_render(f, new))
        if old:
            lint_warns.append(_render(f, old, legacy=True, level="WARN"))

    b_inv = len(INVISIBLE_CHARS_RE.findall(before_text))
    a_inv = len(INVISIBLE_CHARS_RE.findall(after_text))
    if a_inv > b_inv:
        lint_fails.append({"rule": "invisible_watermark_chars", "count": a_inv,
                           "msg": f"改稿比原稿多了隐形零宽或双向控制字符（{b_inv} → {a_inv}），运行 lint --clean-watermarks 清除。"})
    elif a_inv:
        lint_warns.append({"rule": "invisible_watermark_chars", "count": a_inv, "legacy": True,
                           "msg": f"（原稿既有）有 {a_inv} 个隐形字符，运行 lint --clean-watermarks 清除。"})

    after_lint = {"status": "FAIL" if lint_fails else ("WARN" if lint_warns else "PASS"),
                  "stats": a_stats, "fails": lint_fails, "warns": lint_warns}
    status = "FAIL" if (fails or lint_fails) else ("WARN" if (warns or lint_warns) else "PASS")
    return {"status": status, "change_rate": change_rate, "diff_fails": fails, "diff_warns": warns,
            "after_lint": after_lint}

# --------------------------------------------------------------------------
# hook：开场钩子硬检（字数、估算时长、禁词）
# --------------------------------------------------------------------------

def check_hooks(lines: list[str], rate: float = 4.5, voice: Voice | None = None,
                min_chars: int = 7, max_chars: int = 13) -> dict[str, Any]:
    voice = voice or Voice()
    results = []
    for raw in lines:
        h = re.sub(r"^\s*(?:[-*•]|\d+[.、)）])\s*", "", raw).strip()
        if not h or h.startswith("#"):
            continue
        n = count_zh_chars(h)
        est = round(n / rate, 2)
        masked = voice.mask(h)
        banned = [p for p in HARD_CLICHES + HOOK_EXTRA_BANNED if p in masked]
        banned += voice.banned_hits(masked)
        reasons = []
        if not (min_chars <= n <= max_chars):
            reasons.append(f"字数 {n}，要求 {min_chars} 到 {max_chars} 字")
        if est > HOOK_MAX_SEC:
            reasons.append(f"估算 {est}s，超过 {HOOK_MAX_SEC:g}s")
        if banned:
            reasons.append(f"命中禁词：{', '.join(dict.fromkeys(banned))}")
        results.append({"hook": h, "chars": n, "est_sec": est, "pass": not reasons, "reasons": reasons})
    return {"candidates": results, "passed": sum(1 for r in results if r["pass"]), "total": len(results),
            "note": "脚本只查字数、估算时长和禁词。请结合正文核对开场是否适用。"}

# --------------------------------------------------------------------------
# 命令行
# --------------------------------------------------------------------------

def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")

def _print_findings(prefix_fail: str, prefix_warn: str, fails: list[dict[str, Any]], warns: list[dict[str, Any]]) -> None:
    for f in fails:
        print(f"  {prefix_fail} [{f['rule']}] {f['msg']}")
    for w in warns:
        print(f"  {prefix_warn} [{w['rule']}] {w['msg']}")

def _exit_code(failed: bool, report_only: bool) -> int:
    return 0 if report_only else (1 if failed else 0)

def main() -> int:
    ap = argparse.ArgumentParser(description="video-studio 口播稿门禁（lint / diff / hook）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser, track: bool = True) -> None:
        if track:
            p.add_argument("--track", choices=["spoken", "shown"], default="spoken",
                           help="读哪一轨：spoken 读配音文本列（默认），shown 读字幕文本列；纯正文两轨同读")
            p.add_argument("--spoken", dest="track", action="store_const", const="spoken", help=argparse.SUPPRESS)
        p.add_argument("--voice", type=pathlib.Path, help="项目 voice.md：「保留」小节的「」词放行，「禁用」小节的「」词判 FAIL")
        p.add_argument("--report-only", action="store_true", help="只出报告，退出码恒为 0（输入有误仍返回 2）")
        p.add_argument("--json", action="store_true")

    p_lint = sub.add_parser("lint", help="单稿检查")
    p_lint.add_argument("file", type=pathlib.Path)
    p_lint.add_argument("--rate", type=float, default=4.5, help="口播语速（字/秒，默认 4.5）")
    p_lint.add_argument("--clean-watermarks", action="store_true", help="原位清除零宽和双向控制字符")
    p_lint.add_argument("--compare-tracks", action="store_true", help="按表格行核对配音文本和字幕读法，仅提醒")
    common(p_lint)

    p_diff = sub.add_parser("diff", help="改稿前后对比")
    p_diff.add_argument("--before", type=pathlib.Path, required=True)
    p_diff.add_argument("--after", type=pathlib.Path, required=True)
    p_diff.add_argument("--context", action="store_true", help="文本报告附上改动和相邻句，供连读复核")
    common(p_diff)

    p_hook = sub.add_parser("hook", help="开场钩子候选硬检（每行一条）")
    p_hook.add_argument("--candidates", type=pathlib.Path, required=True)
    p_hook.add_argument("--rate", type=float, default=4.5)
    p_hook.add_argument("--min-chars", type=int, default=7)
    p_hook.add_argument("--max-chars", type=int, default=13)
    common(p_hook, track=False)

    args = ap.parse_args()

    try:
        voice = load_voice(args.voice)
        if args.cmd == "lint":
            raw = _read(args.file)
            if args.clean_watermarks:
                cleaned = INVISIBLE_CHARS_RE.sub("", raw)
                if cleaned != raw:
                    args.file.write_text(cleaned, encoding="utf-8")
                    raw = cleaned
            res = run_lint(raw, rate=args.rate, track=args.track, voice=voice, compare_tracks=args.compare_tracks)
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                st = res["stats"]
                print(f"[{res['status']}] {TRACK_LABEL[args.track]}（{st['source_format']}）总字数 {st['total_chars']} | "
                      f"句数 {st['sentence_count']} | 预估时长 {st['est_duration_sec']}s (@{st['speech_rate_cps']}字/s)")
                _print_findings("FAIL", "WARN", res["fails"], res["warns"])
            return _exit_code(res["status"] == "FAIL", args.report_only)

        if args.cmd == "diff":
            before, after = _read(args.before), _read(args.after)
            res = run_diff(before, after, track=args.track, voice=voice)
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                cr = res["change_rate"]
                print(f"[{res['status']}] {TRACK_LABEL[args.track]} 字符修改率 "
                      + (f"{cr * 100:.1f}%" if cr is not None else "未计算"))
                _print_findings("FAIL", "WARN", res["diff_fails"], res["diff_warns"])
                _print_findings("AFTER_FAIL", "AFTER_WARN", res["after_lint"]["fails"], res["after_lint"]["warns"])
                if args.context:
                    print(edit_context(before, after, args.track))
            return _exit_code(res["status"] == "FAIL", args.report_only)

        if args.cmd == "hook":
            res = check_hooks(_read(args.candidates).splitlines(), rate=args.rate, voice=voice,
                              min_chars=args.min_chars, max_chars=args.max_chars)
            if res["total"] == 0:
                print("候选文件里没有可读的钩子（每行一条）。", file=sys.stderr)
                return 2
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                for r in res["candidates"]:
                    print(f"[{'通过' if r['pass'] else '不通过'}] {r['chars']}字/{r['est_sec']}s  {r['hook']}")
                    for why in r["reasons"]:
                        print(f"    - {why}")
                print(f"共 {res['total']} 条，通过 {res['passed']} 条。{res['note']}")
            return _exit_code(res["passed"] == 0, args.report_only)
    except (OSError, UnicodeDecodeError) as e:
        print(f"读不了输入文件：{e}", file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
