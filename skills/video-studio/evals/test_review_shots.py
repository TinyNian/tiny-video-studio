"""用帧号可辨的短片复核取帧，临时素材只在测试目录存在。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review_shots as review
from state_snapshot import save_snapshot


class Selection(unittest.TestCase):
    def setUp(self):
        self.cues = {"起": {"frame": 2}, "转": {"frame": 5}, "落": 8}
        self.shots = [{"id": "A", "start_frame": 0, "end_frame": 5, "cues": ["起", "转"],
                       "subject": {"asset": ["壶身.glb", "壶盖.glb"]}},
                      {"id": "B", "start_frame": 5, "end_frame": 9, "cues": ["落"],
                       "subject": {"asset": "壶盖.glb"}}]

    def test_group_only_declared_reuse(self):
        shots = review.choose(self.shots, [], "壶盖.glb")
        self.assertEqual(shots, self.shots)
        self.assertEqual(review.choose(self.shots, [], "壶身.glb"), self.shots[:1])
        with self.assertRaises(ValueError):
            review.choose(self.shots, ["A", "不存在"], None)

    def test_boundaries_and_cross_shot(self):
        plan = review.moments(self.shots[0], self.cues)
        self.assertEqual(sorted(plan), [0, 2, 4, 5])
        self.assertIn("起", plan[2])
        self.assertIn("转", plan[5])
        self.assertEqual(sorted(review.moments(self.shots[1], self.cues)), [5, 7, 8])

    def test_one_frame_no_cues(self):
        self.assertEqual(list(review.moments(dict(start_frame=7, end_frame=8), {})), [7])

    def test_cross_cut_interval_preserves_frame_order_and_ownership(self):
        clips, plan = review.frame_window(self.shots, self.cues, 3, 7)
        self.assertEqual(clips, self.shots)
        self.assertEqual([list(row) for row in plan], [[3, 4], [5, 6]])
        self.assertEqual(plan[1][5], ["转"])
        for edges in [(-1, 3), (0, 10), (4, 4), (6, 3)]:
            with self.assertRaises(ValueError):
                review.frame_window(self.shots, self.cues, *edges)

    def test_contiguous_frames_use_compact_filter(self):
        self.assertEqual(review.frame_filter(range(13, 5013)), "between(n,13,5012)")

    def test_subtitles_are_taken_from_actual_overlap(self):
        rows = [dict(start=0, end=.5, text="上一镜"), dict(start=.5, end=.7, text="口沿"),
                dict(start=.7, end=1., text="斜看"), dict(start=1., end=1.2, text="后一镜")]
        for timing in [{"blocks": [{"id": 1, "subs": rows}]}, {"subtitles": rows}]:
            result = review.narration(timing, 5, 10, 10)
            self.assertIn("口沿", result)
            self.assertIn("斜看", result)
            self.assertNotIn("上一镜", result)
            self.assertNotIn("后一镜", result)

    def test_sidecar_compares_milliseconds_and_ignores_outer_whitespace(self):
        clock = {"subtitles": [{"start": 0.15, "end": 1.001, "text": " 嘴口 "},
                               {"start": 1.2, "end": 2.2, "text": "再看壶把"}]}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "审片.srt"
            good = ("1\n00:00:00,150 --> 00:00:01,001\n嘴口\n\n"
                    "2\n00:00:01,200 --> 00:00:02,200\n再看壶把\n")
            path.write_text(good, encoding="utf-8-sig")
            self.assertEqual(review.subtitle_differences(path, clock), [])
            path.write_text(good.replace("01,200", "01,210"))
            message, = review.subtitle_differences(path, clock)
            self.assertIn("1.210", message)
            self.assertIn("再看壶把", message)
            path.write_text(good.split("\n\n")[0])
            self.assertIn("再看壶把", review.subtitle_differences(path, clock)[0])

    def test_broken_extra_srt_block_cannot_be_reported_as_identical(self):
        clock = {"subtitles": [{"start": 0, "end": 1, "text": "嘴口"}]}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "未完整导出.srt"
            path.write_text("1\n00:00:00,000 --> 00:00:01,000\n嘴口\n\n"
                            "2\n00:00:02,000 -> 00:00:04,000\n多出来的字")
            with self.assertRaisesRegex(ValueError, "只读到"):
                review.subtitle_differences(path, clock)

    def test_missing_srt_data_is_not_evidence(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.srt"
            path.write_text("no captions")
            with self.assertRaises(ValueError):
                review.subtitle_differences(path, {"subtitles": []})

    def test_word_end_in_seconds_without_end_frame(self):
        self.cues["起"]["endTime"] = .7
        plan = review.moments(self.shots[0], self.cues, around=["起"], total=9, fps=10)
        self.assertEqual(list(plan), [1, 2, 4, 6, 7])

    def test_word_window_keeps_real_boundaries(self):
        self.cues["起"]["endFrame"] = 7
        plan = review.moments(self.shots[0], self.cues, around=["起"], total=9)
        self.assertEqual(sorted(plan), [1, 2, 4, 6, 7])
        self.assertEqual(plan[2], ["起"])
        self.assertEqual(list(review.moments(self.shots[1], self.cues, ["落"], 9)), [7, 8])
        self.cues["起"].update(frame=0, endFrame=9)
        self.assertEqual(list(review.moments(self.shots[0], self.cues, ["起"], 9)), [0, 4, 8])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 FFmpeg")
class RealFrames(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.video = self.root / "短 片.mkv"
        self.data = b"".join(bytes([16 + i * 10]) * 64 * 32 for i in range(20))
        self.encode([])

    def encode(self, filters):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
                        "-s", "64x32", "-r", "10", "-i", "-", *filters, "-c:v", "ffv1",
                        "-fps_mode", "passthrough", str(self.video)], input=self.data, check=True)

    def test_sparse_exact_indices(self):
        from PIL import Image
        indices = [0, 1, 9, 10, 19]
        frames = review.extract(self.video, indices, 10, 64, self.root)
        for i in indices:
            with Image.open(frames[i]) as im:
                self.assertLessEqual(abs(im.convert("L").getpixel((0, 0)) - (16 + i * 10)), 1)

    def test_native_patch_preserves_odd_pixel_origin_and_size(self):
        from PIL import Image
        self.data = bytes(x + y * 4 + i for i in range(20) for y in range(32) for x in range(64))
        self.encode([])
        files = review.extract(self.video, [0, 12], 10, 480, self.root, total=20, crop=[11, 7, 52, 20])
        with Image.open(files[12]) as im:
            self.assertEqual(im.size, (41, 13))
            self.assertEqual(im.convert("L").getpixel((0, 0)), 11 + 7 * 4 + 12)
            self.assertEqual(im.convert("L").getpixel((40, 12)), 51 + 19 * 4 + 12)

    def test_no_filler_or_clamping_for_crop_outside_frame(self):
        for box in [[5, 0, 65, 32], [30, 10, 30, 11], [0, -1, 8, 9]]:
            with TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, "实际画幅"):
                review.extract(self.video, [1], 10, 64, Path(tmp), crop=box)

    def test_hundreds_of_cues_in_one_decode(self):
        self.data *= 40
        self.encode([])
        indices = list(range(0, 800, 2))
        frames = review.extract(self.video, indices, 10, 64, self.root)
        self.assertEqual(list(frames), indices)

    def test_missing_last_frame_is_not_substituted(self):
        with self.assertRaises(ValueError):
            review.extract(self.video, [0, 20], 10, 64, self.root)

    def test_selecting_first_shot_still_checks_actual_end(self):
        for length in [19, 21]:
            with self.subTest(length=length), TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, "末帧"):
                    review.extract(self.video, [0, 2], 10, 64, Path(tmp), total=length)

    def test_wrong_timebase(self):
        self.encode(["-vf", "setpts=PTS+gte(N\\,10)*3"])
        with self.assertRaises(ValueError):
            review.extract(self.video, [2, 13], 10, 64, self.root)

    def test_source_frames_are_candidates_and_preserve_original_indices(self):
        # 同一批已知图案，成片按逆序播放。源片从第 3 帧开始查。
        import random
        frames = [random.Random(i).randbytes(64*32) for i in range(20)]
        self.data = b"".join(frames)
        self.encode([])
        original = self.root / "原素材.mkv"
        self.video.rename(original)
        self.data = b"".join(frames[::-1])
        self.encode([])
        ir = dict(fps=10, resolution=[64, 32], schema_version="video-studio.ir.v1",
                  shots=[dict(id="A", start_frame=0, end_frame=20, render_kind="code_motion",
                              subject=dict(kind="generated_video", asset=original.name))])
        manifest = self.root / "timeline.ir.json"
        manifest.write_text(json.dumps(ir))
        out = self.root / "out"
        cmd = [sys.executable, review.__file__, self.video, "--ir", manifest, "--out-dir", out,
               "--frames", "6", "9", "--source", original, "3", "17", "--width", "224"]
        result = subprocess.run(cmd, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        index = (out / "index.txt").read_text()
        for f in [6, 7, 8]:
            self.assertIn(f"成片 f{f} 对照源帧 {19-f}、", index)
        self.assertNotIn("成片 f19", index)
        self.assertEqual(index.count("对照源帧"), 3)
        self.assertIn("source-001.jpg", index)
        self.assertTrue((out / "source-001.jpg").is_file())

    def test_indistinguishable_and_repeated_frames(self):
        from PIL import Image, ImageDraw
        a = Image.new("L", (192, 108))
        b = a.copy()
        ImageDraw.Draw(b).rectangle((31, 15, 141, 69), fill=240)
        blank, patch = map(review.patch_signature, [a, b])
        self.assertEqual(review.closest_frames(blank, {1: blank, 2: patch}), ([], 0))
        self.assertEqual(review.closest_frames(patch, {1: patch, 2: patch}), ([], 0))
        self.assertEqual(review.closest_frames(patch, {1: patch, 2: blank, 4: patch}), ([1, 4], 2))

    def test_cli_keeps_frame_and_asset_index(self):
        (self.root / "器身.glb").write_bytes(b"fixture")
        ir = {"schema_version": "video-studio.ir.v1", "resolution": [64, 32], "fps": 10,
              "shots": [{"id": "A/近景", "start_frame": 0, "end_frame": 20,
                         "subject": {"kind": "model_3d", "asset": "器身.glb"},
                         "cues": ["词"], "render_kind": "code_motion", "action": "转到嘴背"}]}
        (self.root / "ir.json").write_text(json.dumps(ir))
        (self.root / "timing.json").write_text(json.dumps(
            {"totalDuration": 2, "cues": {"词": {"phrase": "从侧面看", "frame": 4}}}))
        args = [sys.executable, review.__file__, self.video, "--ir", self.root / "ir.json",
                "--timing", self.root / "timing.json", "--out-dir", self.root / "check"]
        result = subprocess.run(args, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        index = (self.root / "check/index.txt").read_text()
        for token in ["A/近景", "从侧面看", "转到嘴背", "器身.glb", "f4"]:
            self.assertIn(token, index)
        self.assertTrue(list((self.root / "check").glob("*.jpg")))
        self.assertFalse((self.root / "check/A").exists())

        # 同一路径换模型后，拿旧快照核对，不能只说文件仍然存在。
        save_snapshot(self.root, "ready", extra_files=["器身.glb"])
        (self.root / "器身.glb").write_bytes(b"new model")
        compare = [*args[:-1], self.root / "compare", "--compare-snapshot", "ready"]
        before = list((self.root / ".video-studio/snapshots").iterdir())
        result = subprocess.run(compare, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        index = (self.root / "compare/index.txt").read_text()
        self.assertIn("与快照不同", index)
        self.assertIn("快照未收录", index)  # 非默认文件名 ir.json
        self.assertIn("与快照一致", index)  # 默认 timing.json
        self.assertEqual((self.root / "器身.glb").read_bytes(), b"new model")
        self.assertEqual(before, list((self.root / ".video-studio/snapshots").iterdir()))
        result = subprocess.run([*args[:-1], self.root / "window", "--frames", "3", "6"],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = (self.root / "window/index.txt").read_text()
        self.assertEqual(rows.count("与前帧差"), 2)
        self.assertIn("f4", rows)
        self.assertIn("从侧面看", rows)
        self.assertNotIn("f6 ", rows)


if __name__ == "__main__":
    unittest.main()
