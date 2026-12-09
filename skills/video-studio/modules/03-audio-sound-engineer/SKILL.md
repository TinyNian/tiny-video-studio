---
name: video-studio-audio-sound-engineer
description: 配音、背景音乐、音效和响度。稿子定稿后用：用豆包 TTS 合成配音并产出 timing.json，配背景音乐和音效，混音，把响度调到目标值，给音效对落点。
---

# 模块 03：配音、背景音乐和音效

稿子定稿后进这一步，产出 `vo_full.wav`、`timing.json`、字幕 `.srt` 和 `master.wav`，分镜按 `timing.json` 排。不改稿子原意，稿子要改就回模块 01。声音的目标和判线（响度、真峰值、三轨齐备）只在入口 [SKILL.md](../../SKILL.md) 铁律第 6 条里写。

说明：下文标注「标杆实测」的数值来自真实 3 分钟科普片实测基准；标注「经验值，未验证」的仅作起步参考。命令都在视频项目目录下执行，用到的素材文件名（`vo_full.wav`、`bgm.wav`、`sfx.wav`）换成项目里的实际文件。

## 一、配音

1. 合成前核对口播稿的“配音文本”和“字幕文本”两列。去掉标点，把阿拉伯数字换成读法后逐字相同才合成，对不上就报错。
2. 按自然段整段合成，不逐句合成再硬塞静音。标杆实测把 3 分钟全稿分成 9 块调用 TTS，块内句间停顿由 TTS 自己生成，块间由脚本留空隙；更早版本把 22 段拆开独立合成并硬插 1.0 到 1.25 秒静音，听起来像逐条报幕而被退回。
3. 停顿长度以实测为准。标杆实测块间空隙在 0.54 到 0.62 秒（末块后 0.82 秒），块内自然停顿中位数 0.33 秒（约半数落在 0.25 到 0.38 秒）。新片建议先按块间 0.5 到 0.6 秒试听校准。
4. 调用 TTS 的参考命令（以豆包 `arkcli` 为例，亦可替换为项目自己的 TTS 工具或真人录音）：

```bash
arkcli +gen --profile <profile> --modality audio "<一块配音文本>" \
  --speaker <音色 ID> --sample-rate 48000 --speech-rate=15 \
  --enable-subtitle --subtitle-format json \
  --additions '{"context_texts":["<这一块的语气说明>"]}' \
  --no-open --format json --save-to <临时目录>
```

   `--speech-rate=15` 是第 08 期用的值，不是通用值。`--enable-subtitle` 返回字级时间戳，字幕靠它切，不靠估算。这条命令本次只用 `--dry-run` 验证了参数能被接受，没有真正调用合成。
5. 每块合成出来后，第 08 期做了三步：`loudnorm=I=-17:TP=-2:LRA=8` 转成单声道 48 kHz，统一各块电平；裁掉首尾静音（前留 35 毫秒、后留 55 毫秒）；加 15 毫秒淡入和 25 毫秒淡出防爆音。出处：`v3-audio/build_v3_vo.py:113-137,186-197`。
6. 缓存键用音色、语速、块文本、语气说明的 md5，改一句只重配所在那一块。出处：`build_v3_vo.py:142-143`。
7. `timing.json`：用 ffprobe 读每块 WAV 的真实时长，按“块时长加块间空隙”累加出每块的 `voStart` 和 `voEnd`，再把各块摆到静音底轨上混成 `vo_full.wav`，总帧数是总时长乘 fps 四舍五入。出处：`build_v3_vo.py:218,380-410,429,453`。字段契约见 [timeline-ir-schema.md](../../methods/timeline-ir-schema.md)。

## 二、背景音乐和音效

背景音乐的电平靠单独导出背景音乐轨再实测来定，不按源文件的平均响度推算。出处见本节第 3 条。

1. 量源响度：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/loudness.py bgm.wav --measure-only
```

2. 定增益，单独导出背景音乐轨（只带增益和淡入淡出，不带旁白），再量。旁白期和片尾期分段量，窗口用 `cut.py` 截：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/audio.py bgm.wav --gain 3 --fade-in 0.6 --fade-out 1.8 -o bgm_stem.wav --overwrite
python3 ~/.agents/skills/ffmpeg-skill/scripts/cut.py bgm_stem.wav --start 10 --end 20 -o stem_talk.wav --overwrite
python3 ~/.agents/skills/ffmpeg-skill/scripts/loudness.py stem_talk.wav --measure-only
```

3. 标杆实测参考：源 `music.wav` 为 -31.0 LUFS（实测），旁白期乘 1.52（约 +3.6 dB），片尾前 0.6 秒起用 2.2 秒推到 2.95 倍（再约 +5.8 dB），实测导出底乐轨旁白期 -28.1 LUFS、片尾期 -23.8 LUFS；配 -17.5 LUFS 旁白轨，旁白期背景音乐比旁白低约 10.6 dB。切忌不量源响度就直接把低电平底乐乘 0.1 压没。
4. 音效从 `sound` 技能（Freesound）里选，优先 CC0。每条音效和背景音乐的来源与许可要留记录：第 08 期写在 `shared-audio/audio-event-map.json`，每条事件有 `asset` 和 `license` 字段；没有事件表的项目，放在立项模板约定的 `audio-licenses/` 目录。
5. 音效落点用 `sfx_attack.py`。它量出音效从文件开头到“电平第一次达到该文件峰值下 30 dB”的时间（相对该文件自己的峰值，不是 -30 dBFS），再算放置时间：

```bash
python3 ~/.agents/skills/video-studio/scripts/sfx_attack.py sfx.wav --at 2.5
```

   前面有 0.3 秒静音的测试音效，输出 `起音时间 0.3000 秒` 和 `放置时间 2.2000 秒`。放置时间就是下面 `--effects-start` 或 `adelay` 的值。目标时刻比起音时间还早时，放置时间钳到 0，并在 stderr 打警告，这时起音会晚于目标。裁剪过的音效要先存成片段文件再量：第 08 期的一个 chime 整段起音 0.2807 秒，截 3 到 10 秒的片段后是 0.0000 秒。第 08 期自己没做这一步，直接把音效 `adelay` 到目标秒。

## 三、混音：两条路

### 路线一：一首背景音乐加一两个音效

用 ffmpeg-skill 的 `audio.py`，一条命令出混音：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/audio.py vo_full.wav --music bgm.wav --music-volume 3 --music-fade-out 1.8 --effects sfx.wav --effects-start 2.2 --effects-volume -14 --stereo -o mix.wav --overwrite
```

- `--music-volume` 和 `--effects-volume` 的数值是加在源文件上的 dB 增益（滤镜图里是 `volume=3dB`），混出来是多少 LUFS 要另外量，数值按上一节实测的结果定。
- 旁白是单声道时，输出也是单声道，要立体声加 `--stereo`。输出的 WAV 是 16-bit（`pcm_s16le`），第 08 期的母带同样是 16-bit 48 kHz 双声道（ffprobe 实测）。
- `--effects` 一次只收一个文件、一个起点。第二个音效把上一遍的输出当输入再跑一遍，实测第二个音效的起音落在 14.5 秒：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/audio.py mix.wav --effects sfx2.wav --effects-start 14.5 --effects-volume -14 -o mix2.wav --overwrite
```

- 背景音乐中途要变电平（比如片尾推升），用 `--gain-envelope-target music --gain-point 19.4=0 --gain-point 21.6=5.8`，加在上面的命令里。实测推升点之前两版混音完全相同，之后背景音乐变大。
- 第 08 期没有压低背景音乐，旁白和背景音乐靠电平差分开。要压低就加 `--duck`。压低有两条实测提醒，都是用合成人声做的，真人声没测：
  - 恢复时间短于句间停顿，背景音乐就会在每句之间起伏。人声停顿 0.6 秒、`--duck-release` 用默认的 400 毫秒时，停顿开始约 0.3 秒后背景音乐已经回升全部 6 dB；调到 1000 毫秒，整个停顿里仍然低 6 dB。
  - 人声太轻时压低不生效。人声 -36.0 LUFS 时，默认门限 -26 dBFS 下压低量是 0.0 dB；`--duck-threshold -40` 后回到 6.0 dB（按 `audio.py` 同一张滤镜图单独导出背景音乐轨测得）。

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/audio.py vo_full.wav --music bgm.wav --music-volume 3 --duck --duck-amount 6 --duck-threshold -40 -o mix_duck.wav --overwrite
```

### 路线二：音效多、要裁剪变调

在项目里写一个构建脚本，结构照第 08 期 `v3-audio/build_v3_master_audio.py`。那一期有 15 路输入：旁白 1 路、背景音乐 1 路、音效 13 路（来自 4 个音效文件，按需裁剪、调音量、淡入淡出，再 `adelay` 到目标秒，其中一路用 `asetrate=38400,aresample=48000` 降调）。整个构建分四步：

1. 单独导出背景音乐轨，分段量旁白期和片尾期的响度（`:48-66`）。
2. 每个音效用 `sfx_attack.py` 量起音，放置秒等于目标秒减起音时间。
3. 全部送进一次 `amix=inputs=N:duration=first:dropout_transition=0:normalize=0`（`:69-110`）。第 08 期没有用 sidechain。
4. 混完的文件过一遍响度归一化（`:130-140`），再量母带。

下面的骨架用替身素材跑通过，滤镜写法和第 08 期一致：

```python
import os, re, subprocess
SFX_ATTACK = os.path.expanduser("~/.agents/skills/video-studio/scripts/sfx_attack.py")
total, refs_start = 24.0, 20.0                       # 来自 timing.json：总时长、片尾起点
swell = refs_start - 0.6
bgm_vol = f"if(lt(t,{swell:.2f}),1.0,1.0+1.0*min(1,(t-{swell:.2f})/2.2))"   # 旁白期静态，片尾推升
bgm = (f"atrim=0:{total:.3f},asetpts=PTS-STARTPTS,aresample=48000,volume='{bgm_vol}':eval=frame,"
       f"afade=t=in:st=0:d=0.6,afade=t=out:st={total-1.8:.3f}:d=1.8")

def lufs(path, ss=None, dur=None):                   # 分段量响度
    cmd = ["ffmpeg", "-nostats"] + (["-ss", str(ss)] if ss is not None else []) + (["-t", str(dur)] if dur else [])
    err = subprocess.run(cmd + ["-i", path, "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s*([-\d.]+)\s*LUFS", err)[-1])

subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "bgm.wav", "-af", bgm, "-ar", "48000", "-ac", "2", "bgm_check.wav"], check=True)
print("背景音乐 旁白期", lufs("bgm_check.wav", 3, 10), "片尾期", lufs("bgm_check.wav", refs_start + 1.0, 2.0))

def place(sfx, at):                                  # 目标秒 -> 放置毫秒
    out = subprocess.run(["python3", "-B", SFX_ATTACK, sfx, "--at", str(at)], capture_output=True, text=True, check=True).stdout
    return int(float(re.search(r"放置时间 ([\d.]+) 秒", out).group(1)) * 1000)
d1, d2 = place("sfx.wav", 2.5), place("sfx2.wav", 14.5)

fc = (f"[0:a]aresample=48000,pan=stereo|c0=c0|c1=c0[vo];[1:a]{bgm}[bgm];"
      f"[2:a]aresample=48000,volume=0.2,adelay={d1}|{d1}[s1];[3:a]aresample=48000,volume=0.2,adelay={d2}|{d2}[s2];"
      f"[vo][bgm][s1][s2]amix=inputs=4:duration=first:dropout_transition=0:normalize=0[mix]")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "vo_full.wav", "-i", "bgm.wav", "-i", "sfx.wav", "-i", "sfx2.wav",
                "-filter_complex", fc, "-map", "[mix]", "-t", f"{total:.3f}", "-ar", "48000", "-ac", "2", "mix_raw.wav"], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "mix_raw.wav", "-af", "loudnorm=I=-18:TP=-1.5:LRA=9",
                "-t", f"{total:.3f}", "-ar", "48000", "-ac", "2", "master.wav"], check=True)
print("母带", lufs("master.wav"))
```

两条路的成片都要过 `qa_gate.py`，用法见模块 04。

## 四、响度

目标 -18 LUFS，容差 ±1.0，真峰值判线见入口铁律第 6 条。下面是怎么量、怎么调。

1. 混完先量，落在容差内就不用再调：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/loudness.py mix.wav --measure-only
```

2. 需要调时优先用 `loudness.py`，两遍归一化，并报告 loudnorm 走的是 linear 还是 dynamic（判断逻辑在 `~/.agents/skills/ffmpeg-skill/scripts/loudness.py` 的 `loudnorm_mode`）：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/loudness.py mix.wav -I -18 --tp -1.5 -o master.wav --overwrite --json-brief
```

   看输出里的 `result.loudnorm_mode`。`linear` 是整体平移增益，不改动态。`dynamic` 是 loudnorm 退回到压缩动态，结果可能偏离目标，`result.note` 会说明原因；这时看 `result.input_i`（归一化后的响度）还在不在容差内。`--tp -1.5` 是第 08 期用的上限，比判线 -1.0 低 0.5 dB（`build_v3_master_audio.py:134`）。
3. 单遍 loudnorm 是第 08 期实际用的做法，量出来在容差内就可以交，不必改成两遍：

```bash
ffmpeg -y -i mix_raw.wav -af loudnorm=I=-18:TP=-1.5:LRA=9 -ar 48000 -ac 2 master.wav
```

   实测：第 08 期母带 `v3_master.wav` 是 -18.05 LUFS、真峰值 -3.8 dBTP；替身素材混音单遍后是 -17.9 LUFS、真峰值 -5.1 dBTP。
4. 带爆破音的人声会让归一化落到容差外。实测一段整体 -21.5 LUFS、峰值到 0.0 dBFS 的人声：单遍 loudnorm 得 -20.9 LUFS；`loudness.py` 得 -19.3 LUFS 并报 `dynamic`；先用限幅器压峰，再跑 `loudness.py`，得 -18.4 LUFS，仍报 `dynamic` 但回到容差内：

```bash
python3 ~/.agents/skills/ffmpeg-skill/scripts/audio.py voice.wav --limit --limit-mode true-peak --limit-ceiling -6 -o voice_limited.wav --overwrite
```

   这是合成信号上的结果，真人声上限幅多少合适没测，限幅后要重新量。
5. 响度以成片音轨为准。第 08 期 `v3_master.wav` 是 -18.05 LUFS，渲染出来的成片音轨是 -18.06 LUFS（实测），只有这一个样本，换编码设置要重新量。

## 五、交付物和检查

- 交付：`vo_full.wav`、`timing.json`、字幕 `.srt`、`master.wav`，以及音效和背景音乐的来源许可记录。实测的背景音乐电平、母带响度和真峰值，记进项目档案的“BGM 与音效”一栏。
- 字幕时间来自 TTS 返回的字级时间戳。字幕和音频的误差上限没有实测依据，建议值 0.1 秒（经验值，未验证），分镜出来后对着画面听一遍。
- 成片过 `qa_gate.py`，它量的是最终视频的音轨。

## 六、没验证的部分

- 压低恢复时间和门限的数据来自合成噪声做的人声替身，没在真实配音上测。
- `arkcli` 命令只做了 `--dry-run`，没有真合成，也没和 Remotion 的渲染链路对接测过。
- 路线二的骨架用替身素材跑通，滤镜写法与第 08 期一致，但没有拿真实 13 路音效重跑。
