"""有意破坏一处输入，检查能否定位到具体的镜头或时间。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_shots import validate


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.shot = {"id": "近景", "start_frame": 0, "end_frame": 30,
                     "cues": ["壶嘴"], "render_kind": "code_motion",
                     "subject": {"kind": "code_graphic"}}
        self.ir = {"schema_version": "video-studio.ir.v1", "fps": 30,
                   "resolution": [1920, 1080],
                   "shots": [self.shot, dict(self.shot, id="转场", start_frame=30,
                                             end_frame=60, cues=[])]}
        self.cue = {"frame": 6, "time": 0.2, "phrase": "壶嘴"}
        self.timing = {"fps": 30, "totalDuration": 2, "cues": {"壶嘴": self.cue},
                       "timing_source": "word_aligned",
                       "blocks": [{"id": 1, "subs": [
                           {"start": 0, "end": 0.5, "text": "看壶嘴"},
                           {"start": 0.5, "end": 1, "text": "再看把孔"}]}]}

    def errors(self):
        return {e["rule"] for e in validate(self.ir, self.timing)["errors"]}

    def test_end_seconds_without_end_frame(self):
        self.cue.pop("time")
        self.cue["endTime"] = .75
        self.assertFalse(self.errors())
        for end in [.05, 9., 1e308]:
            self.cue["endTime"] = end
            self.assertIn("cue_time_mismatch", self.errors())

    def test_original_and_optional_fields(self):
        self.assertEqual(validate(self.ir, self.timing)["status"], "PASS")
        self.assertEqual(validate(self.ir)["status"], "WARN")
        del self.shot["cues"]
        del self.timing["cues"]
        self.assertEqual(validate(self.ir, self.timing)["status"], "PASS")
        self.assertEqual(validate(self.ir)["status"], "PASS")

    def test_legacy_integer_frame_and_half_frame(self):
        for value in [0, {"frame": 29}, {"frame": 1, "time": 1.5 / 30}]:
            self.timing["cues"]["壶嘴"] = value
            self.assertEqual(validate(self.ir, self.timing)["status"], "PASS")

    def test_stale_cue(self):
        del self.timing["cues"]["壶嘴"]
        error = validate(self.ir, self.timing)["errors"][0]
        self.assertEqual(error["rule"], "missing_cue")
        self.assertEqual(error["shot_id"], "近景")
        self.assertIn("壶嘴", error["msg"])

    def test_clock_mismatch(self):
        self.cue["frame"] += 1
        self.assertIn("cue_time_mismatch", self.errors())
        self.timing["fps"] = 24
        self.assertIn("cue_fps_mismatch", self.errors())

    def test_transition_is_not_a_hard_error(self):
        self.cue.update(frame=30, time=1)
        report = validate(self.ir, self.timing)
        self.assertEqual(report["status"], "WARN")
        self.assertEqual(report["warnings"][0]["rule"], "cue_outside_shot")

    def test_stale_end_of_word(self):
        self.cue.update(endFrame=5)
        self.assertIn("invalid_cue_frame", self.errors())
        self.cue.update(endFrame=60, endTime=.3)
        self.assertIn("cue_time_mismatch", self.errors())
        self.cue.update(endTime=2)
        self.assertFalse(self.errors())

    def test_legacy_repeated_word_going_backwards(self):
        self.shot["cues"].append("旧位置")
        self.timing["cues"]["旧位置"] = 2
        report = validate(self.ir, self.timing)
        self.assertEqual(report["status"], "WARN")
        self.assertEqual(report["warnings"][0]["rule"], "cue_order_reversed")

    def test_bad_frame_and_key(self):
        for value in [-1, 60, True, "6", None, 0.4, {"time": 0.2}]:
            with self.subTest(value=value):
                self.timing["cues"]["壶嘴"] = value
                self.assertIn("invalid_cue_frame", self.errors())
        for value in ["壶嘴", [""], [[]], [None]]:
            self.shot["cues"] = value
            self.assertIn("invalid_shot_cues", self.errors())

    def test_invalid_subtitle_order_or_time(self):
        subs = self.timing["blocks"][0]["subs"]
        subs.reverse()
        self.assertIn("subtitle_time_invalid", self.errors())
        subs.reverse()
        for value in [float("nan"), float("inf"), True, -1]:
            subs[0]["start"] = value
            self.assertIn("subtitle_time_invalid", self.errors())

    def test_legacy_flat_subtitles_use_the_same_checks(self):
        block = self.timing["blocks"][0]
        self.timing["subtitles"] = block.pop("subs")
        self.assertFalse(self.errors())
        self.timing["timing_source"] = "estimated"
        self.timing["subtitles"][0].update(text="嘴口，" * 10, start=-1)
        self.assertTrue({"subtitle_not_word_aligned", "subtitle_time_invalid",
                         "subtitle_has_punctuation", "subtitle_too_long"} <= self.errors())

    def test_legacy_subtitle_after_video(self):
        self.timing["subtitles"] = self.timing["blocks"][0].pop("subs")
        self.timing["subtitles"][-1]["end"] = 8
        self.assertIn("subtitle_time_invalid", self.errors())

    def test_no_vo_id_invented_for_legacy_subtitles(self):
        self.timing["subtitles"] = self.timing.pop("blocks")[0]["subs"]
        self.shot["audio"] = {"vo_segment_id": 1}
        self.assertIn("missing_vo_segment", self.errors())

    def test_run_on_single_character_is_for_review_only(self):
        rows = self.timing["blocks"][0]["subs"]
        rows[0].update(text="卷曲尺")
        rows[1].update(text="度")
        result = validate(self.ir, self.timing)
        self.assertEqual(result["status"], "WARN")
        self.assertIn("卷曲尺", result["warnings"][0]["msg"])
        self.assertIn("度", result["warnings"][0]["msg"])
        rows[1].update(start=.8, text="铫")
        self.assertEqual(validate(self.ir, self.timing)["status"], "PASS")

    def test_no_blank_or_numeric_subtitle(self):
        for value in [None, 12, "   "]:
            self.timing["blocks"][0]["subs"][0]["text"] = value
            self.assertIn("invalid_subtitle_text", self.errors())

    def test_bad_field_types_stay_in_report(self):
        for key, rule in [("render_kind", "invalid_render_kind"), ("density_tier", "invalid_density_tier")]:
            original = self.shot.get(key)
            for value in [[], {}, ["model_3d"]]:
                self.shot[key] = value
                self.assertIn(rule, self.errors())
            self.shot[key] = original
        self.shot["subject"]["kind"] = {}
        self.assertIn("invalid_subject_kind", self.errors())
        self.shot["start_frame"] = False
        self.assertIn("invalid_frame_range", self.errors())

    def test_clock_frame_count_has_not_been_left_behind(self):
        self.timing["totalFrames"] = 60
        self.assertEqual(validate(self.ir, self.timing)["status"], "PASS")
        self.timing["totalFrames"] = 30
        self.assertIn("timing_frame_count_mismatch", self.errors())

    def test_integer_zero_id_is_distinct_from_missing(self):
        self.shot["id"] = 0
        self.ir["shots"][1]["id"] = "0"
        self.assertIn("duplicate_shot_id", self.errors())

    def test_asset_is_nonempty_file(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            self.shot["subject"] = {"kind": "model_3d", "asset": ["身.glb", "盖.glb"]}
            (root / "身.glb").write_bytes(b"body")
            other = root / "盖.glb"
            for make in [other.mkdir, other.touch]:
                make()
                report = validate(self.ir, self.timing, root)
                self.assertEqual(report["status"], "FAIL")
                self.assertIn("盖.glb", report["errors"][0]["msg"])
                other.rmdir() if other.is_dir() else other.unlink()
            other.write_bytes(b"lid")
            self.assertEqual(validate(self.ir, self.timing, root)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
