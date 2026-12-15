"""短样片和正片可能同分辨率、同帧率、响度都合格。"""
import argparse
import json
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import qa_gate as qa


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.media = dict(fps=30, width=1920, height=1080)
        self.ir = dict(fps=30, resolution=[1920,1080], shots=[dict(id="A", start_frame=0, end_frame=17530)])

    def check(self, count):
        fails, warns = [], []
        qa.check_against_ir(self.ir, self.media, fails, warns, decoded_frames=count)
        return fails, warns

    def test_full_match(self):
        self.assertEqual(self.check(17530), ([], []))

    def test_sample_cannot_replace_delivery(self):
        for count in [438, 17529, 17531]:
            fails, _ = self.check(count)
            self.assertIn(str(count), fails[0])
            self.assertIn("17530", fails[0])

    def test_no_silent_approval_if_scan_missing(self):
        self.assertTrue(self.check(0)[0])

    def test_equal_duration_can_still_start_apart(self):
        for video, audio, expected in [(0., .6, "晚"), (.6, 0., "早"), (.4, .4, None),
                                       (None, .2, None), (0., .003, None)]:
            media = dict(self.media, video_start_sec=video, audio_start_sec=audio, av_drift_sec=0.)
            message = qa.stream_offset_warning(media)
            if expected:
                self.assertIn(expected, message)
                self.assertIn("18.0 帧", message)
            else:
                self.assertIsNone(message)

    def test_dark_and_held_intervals_cover_context_without_crossing_video_ends(self):
        scan = dict(luma_frames_read=120, black=[dict(start=0., end=1.2, duration=1.2)],
                    frozen=[dict(start=1., end=4., duration=3.)])
        with tempfile.TemporaryDirectory() as out, patch.object(qa, "extract_frame", return_value=True), \
                patch.object(qa, "_label"), patch.object(qa, "tile_images"):
            result = qa.interval_strips("v", Path(out), scan, 30, [])
            self.assertEqual([r["frames"] for r in result["shown"]], [[0, 18, 37], [29, 75, 119]])
            self.assertEqual(result["skipped"], [])
            scan["frame_clock"] = {"first_mismatch": 5}
            result = qa.interval_strips("v", Path(out), scan, 30, [])
            self.assertFalse(result["shown"])
            self.assertEqual(len(result["skipped"]), 2)

    def test_last_valid_cut_is_not_rounded_out(self):
        self.ir["shots"].append(dict(start_frame=17527, end_frame=17530))
        good, dropped = qa.collect_cuts(argparse.Namespace(cuts=None), self.ir, self.media, 584.333)
        self.assertFalse(dropped)
        self.assertEqual(good[0]["frame"],17527)

    def test_exact_frame_time_is_not_rounded_into_next_frame(self):
        for fps in [23.976, 24, 25, 29.97, 30, 50, 59.94, 60]:
            self.assertEqual(float(qa.frame_seek(0, fps)), 0.)
            for n in [1, 17, 119, 719, 17529]:
                t = round(n / fps, 3)
                seek = float(qa.frame_seek(t, fps))
                self.assertGreater(seek, (n-1+.49)/fps)
                self.assertLess(seek, (n-.49)/fps)
                self.assertAlmostEqual(qa.frame_time(t, fps), n/fps, places=5)

    def test_one_metadata_entry_per_decoded_frame(self):
        log = ("frame:0 pts:0 pts_time:0\nlavfi.signalstats.YAVG=1.1e+02\n"
               "frame:1 pts:33333 pts_time:3.333e-02\nlavfi.signalstats.YAVG=100\n")
        with patch.object(qa.subprocess, "run", return_value=subprocess.CompletedProcess([],0,log,"")):
            result = qa.builtin_scan(Path("test.mp4"), False, .066, 30)
        self.assertEqual(result["luma_frames_read"],2)

    def test_uneven_playback_even_when_count_duration_and_rate_match(self):
        # 首尾和总帧数不变，片中逐渐慢五帧，再回到原位。
        samples = [((i + max(0, min(5, (i-30)/6, (160-i)/6)))/30, 80.) for i in range(200)]
        clock = qa.frame_clock(samples, 30)
        self.assertEqual(clock["first_mismatch"], 34)
        self.assertEqual(clock["peak_offset_frames"], 5.)

    def test_common_start_offset_and_fractional_frame_rate(self):
        fps = 30000 / 1001
        samples = [(round(.43+i/fps, 6), 90.) for i in range(42000)]
        self.assertIsNone(qa.frame_clock(samples, fps)["first_mismatch"])
        self.assertIsNotNone(qa.frame_clock(samples, 30)["first_mismatch"])
        self.assertIsNone(qa.frame_clock([], fps))

    def test_equal_row_means_do_not_hide_horizontal_motion(self):
        # 两帧只交换了亮条位置，每行均值和整片色带完全一样。
        a = bytes([200, 200, 200] * 4 + [40, 40, 40] * 12) * 120
        b = bytes([40, 40, 40] * 12 + [200, 200, 200] * 4) * 120
        with tempfile.TemporaryDirectory() as folder:
            for raw, expected in [(a + b, 80), (b + b, 0)]:
                proc = subprocess.CompletedProcess([], 0, raw, b"")
                with patch.object(qa.subprocess, "run", return_value=proc):
                    result = qa.build_rhythm_barcode(Path("test.mp4"), Path(folder) / "out.jpg",
                                                     16, [], self.ir)
                self.assertEqual(result["motion_l1_avg"], expected)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.video = root / "shot.mp4"
        self.video.write_bytes(b"current")
        self.report = root / "qa_report.json"
        self.report.write_text('{"status":"PASS","video":"old.mp4"}')
        self.args = argparse.Namespace(video=self.video, ir=None, out_dir=root, cuts=None,
                                       lufs_tol=1., target_lufs=-18., allow_high_calm=False,
                                       report_only=False, json=True)
        self.media = dict(width=320, height=240, fps=30, duration_sec=2, video_duration_sec=2,
                          av_drift_sec=0, has_audio=True, pix_fmt="yuv420p")
        self.scan = dict(black=[], frozen=[], silence=[], luma_spikes=[], luma_frames_read=60,
                         ffmpeg_returncode=0)

    def test_scan_interruption_cannot_leave_previous_pass(self):
        with patch.object(qa, "probe_media", return_value=self.media), \
                patch.object(qa, "measure_audio_ebur128", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                qa.run(self.args)
        current = json.loads(self.report.read_text())
        self.assertEqual(current["status"], "INCOMPLETE")
        self.assertEqual(current["video"], str(self.video))

    def test_changed_source_during_evidence_cannot_pass(self):
        def render(*args, **kwargs):
            self.video.write_bytes(b"changed")
            return {"contact_sheet": {}, "opening_strip": {}, "errors": []}
        with patch.object(qa, "probe_media", return_value=self.media), \
                patch.object(qa, "measure_audio_ebur128", return_value=dict(integrated_lufs=-18., true_peak_dbtp=-3.)), \
                patch.object(qa, "builtin_scan", return_value=self.scan), \
                patch.object(qa, "find_ffmpeg_skill", return_value=(None, [])), \
                patch.object(qa, "build_evidence", side_effect=render), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa.run(self.args), 1)
        result = json.loads(self.report.read_text())
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("视频文件", "".join(result["hard_gate_fails"]))

    def test_shot_id_never_creates_another_directory(self):
        self.assertEqual(qa.file_label("S02/嘴口"), "S02_嘴口")
        self.assertNotIn("%", qa.file_label("切点%03d"))


if __name__ == "__main__":
    unittest.main()
