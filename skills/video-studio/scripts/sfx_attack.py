#!/usr/bin/env python3
"""量音效的起音时间：从文件开头到电平第一次达到「该文件自身峰值 - 30 dB」的时刻。

阈值是相对峰值，不是 -30 dBFS。带 --at 时再算音效该放在第几秒：目标秒 - 起音时间；
结果为负就钳到 0，并在 stderr 警告（起音会比目标晚）。只出报告，不是门禁。
输入文件或 ffmpeg 出错时把原因打到 stderr，退出码 2。

用法（在视频项目目录下执行）：
  python3 ~/.agents/skills/video-studio/scripts/sfx_attack.py sfx/ping.mp3 --at 106.3
"""
import argparse
import struct
import subprocess
import sys

SR = 24000  # 量起音只需要 24 kHz 单声道，精度约 0.04 毫秒


def fail(msg):
    print(f"错误：{msg}", file=sys.stderr)
    raise SystemExit(2)


def attack_sec(path, rel_db):
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR),
                            "-f", "s16le", "-"], capture_output=True)
    except FileNotFoundError:
        fail("找不到 ffmpeg")
    if r.returncode != 0:
        fail(f"ffmpeg 读取 {path} 失败（退出码 {r.returncode}）：\n{r.stderr.decode(errors='replace').strip()}")
    n = len(r.stdout) // 2
    samples = struct.unpack(f"<{n}h", r.stdout[:n * 2])
    peak = max((abs(v) for v in samples), default=0)
    if peak == 0:
        fail(f"{path} 没有声音（全是静音或没有音频流），量不出起音")
    threshold = peak * 10 ** (-rel_db / 20)
    return next(i for i, v in enumerate(samples) if abs(v) >= threshold) / SR


def main():
    ap = argparse.ArgumentParser(description="量音效起音时间；带 --at 时算音效放置时间")
    ap.add_argument("sfx", help="音效文件（wav/mp3 等 ffmpeg 能读的格式）")
    ap.add_argument("--at", type=float, metavar="秒", help="想让起音落在成片的第几秒")
    ap.add_argument("--rel-db", type=float, default=30.0, help="比文件峰值低多少 dB 算起音，默认 30")
    args = ap.parse_args()

    attack = attack_sec(args.sfx, args.rel_db)
    print(f"起音时间 {attack:.4f} 秒（该文件峰值 -{args.rel_db:g} dB 处）", flush=True)
    if args.at is not None:
        place = args.at - attack
        if place < 0:
            print(f"警告：目标 {args.at:.4f} 秒早于起音时间 {attack:.4f} 秒，放置时间钳到 0，"
                  f"实际起音落在 {attack:.4f} 秒，比目标晚 {attack - args.at:.4f} 秒", file=sys.stderr)
            place = 0.0
        print(f"放置时间 {place:.4f} 秒（目标 {args.at:.4f} - 起音 {attack:.4f}）")


if __name__ == "__main__":
    main()
