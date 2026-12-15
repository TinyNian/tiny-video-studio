---
title: 怎样检查口播与改稿
type: method-reference
version: 4.0
updated: 2026-12-15
---

# 口播与改稿

把原话和对应画面一起看。开场可以从眼前的变化、疑问或原话开始，看后文能否回应。改稿只动委托范围，连读改动和相邻句，检查证据、条件、否定和语气。数字还在全文里，也可能已归错人或事。

需要排查模板感时，提取各段首句连读，看看段落是否反复报幕。气口太长就试读后断句。保留作者用得自然的因果词、术语和口头习惯。声线和类比是否合适要听原声判断。

## 可选的脚本检查

[script_deai_gate.py](../scripts/script_deai_gate.py) 的规则适合中文口播。按项目选择检查项，原文引用和刻意的文体要回到语境判断。下例的 `$V` 是技能根目录。

```sh
python3 "$V/scripts/script_deai_gate.py" lint draft.md --track spoken
python3 "$V/scripts/script_deai_gate.py" diff --before draft.md --after edited.md --context
python3 "$V/scripts/script_deai_gate.py" hook --candidates hooks.txt
```

`lint` 排查禁词、气口和缺少出处的说法。分轨稿可用 `--track shown` 读展示文本，或用 `--compare-tracks` 对读。`diff` 会标出数字和专名丢失、否定变化及改动过大等风险，不能证明事实正确。`hook` 每行读一条候选，估计的时长只供选稿。

## 项目口语规则

`--voice voice.md` 只读两类小节，其余内容不读：

- 标题含“保留”的小节：里面所有「」括起来的短语是放行词。放行词本身不报禁词，同一句里别的禁词照报。「不是…而是」这样用省略号隔开的写法，按“中间隔着几个字”匹配。
- 标题含“禁用”的小节：里面所有「」括起来的短语是项目禁词，命中判 FAIL。

放行词和禁词冲突时放行优先。标题同时含“保留”和“禁用”的小节读不了，脚本会给一条警告。

```markdown
## 保留的口头习惯
- 讲到转折我常说「换句话说」。

## 禁用词
- 「词一」「词二」
```
