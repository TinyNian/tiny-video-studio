"""同词多次出现时，核对词条所指的那一次发音。"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import align_vo_subtitles as align

def tokens(text):
    return [(ch, i / 10, (i+1) / 10) for i, ch in enumerate(text)]

class AlignTests(unittest.TestCase):
    def test_unmarked_sound_after_cue_with_trim_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "samples.wav"
            with wave.open(str(audio), "wb") as f:
                f.setparams((1, 2, 8000, 0, "NONE", ""))
                for active, duration in [(0, .2), (1, .1), (0, .3), (1, .4), (0, .2), (1, .3)]:
                    f.writeframes((b"\x00\x10" if active else b"\0\0") * int(duration * 8000))
            spans = []
            t0, _ = align.detect_speech_bounds(audio, activity=spans)
            self.assertAlmostEqual(t0, .165)
            words = [("甲", .2-t0, .3-t0), ("乙", 1.2-t0, 1.5-t0)]
            missing = align.unmarked_audio(words, spans, t0, 2.0)
            self.assertEqual(missing, {2.135: (2.435, 2.835)})

    def test_continuous_word_tail_is_not_a_separate_sound(self):
        words = [("甲", 0, .2), ("乙", .8, 1.)]
        self.assertFalse(align.unmarked_audio(words, [(0, .42), (.8, 1.)], 0, 0))

    def test_no_invented_clock(self):
        for words in ["", "完全无关", "壶", "壶盖", "壶嘴在"]:
            with self.subTest(words=words), self.assertRaises(ValueError):
                align.align_char_times("壶嘴", tokens(words), 2)

    def test_preserve_range_spoken_once(self):
        for text in ["百分之八到十五", "百分之八到百分之十五"]:
            with self.subTest(text=text):
                result = align.align_char_times("8%到15%", tokens(text), 2)
                self.assertEqual(result[0][0], 0)
                self.assertEqual(result[2], (.4, .5))
                self.assertEqual(result[3][0], .5)
                self.assertEqual(result[-1][1], len(text) / 10)
        with self.assertRaises(ValueError):
            align.align_char_times("8%到15%", tokens("百分之八到十六"), 2)

    def test_numbers_and_years(self):
        for text, spoken in [("2015年", "二零一五年"), ("2.5", "二点五"), ("20", "20"),
                             ("两把壶", "二把壶")]:
            with self.subTest(text=text):
                times = align.align_char_times(text, tokens(spoken), 2)
                self.assertEqual(times[0][0], 0)
                self.assertEqual(times[-1][1], len(spoken)/10)

    def test_year_with_spaces_keeps_the_actual_reading(self):
        for word in ["二零零六年", "二千零六年", "2006年"]:
            times = align.align_char_times("2006 年", tokens(word), 2)
            self.assertEqual(times[-1], (.4, .5))
        with self.assertRaises(ValueError):
            align.align_char_times("2006 年", tokens("二零零七年"), 2)

    def test_fraction_is_one_timed_unit_only_for_the_spoken_fraction(self):
        t = align.align_char_times("自旋 1/2", tokens("自旋二分之一"), 2)
        self.assertEqual(t[-3:], [(.2, .6)] * 3)
        for wrong in ["三分之一", "二分之三", "一分之二", "12"]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                align.align_char_times("1/2", tokens(wrong), 2)

    def test_superscript_and_exact_numeric_token(self):
        for text, phrase in [("10³⁴", "十的三十四次方"), ("10⁻³", "十的负三次方"), ("1/2", "二分之一")]:
            with self.subTest(text=text):
                t = align.align_char_times(text, tokens(phrase), 2)
                self.assertEqual(t, [(0., len(phrase)/10)] * len(text))
                numeric = [{"words": [dict(word=text, startTime=.29, endTime=1.07)]}]
                clock = align.flatten_tts_words(numeric, 0, 2)
                self.assertEqual(align.align_char_times(text, clock, 2), [(.29, 1.07)] * len(text))
        for wrong in ["十", "十的三十五次方", "一后面三十四个零"]:
            with self.assertRaises(ValueError):
                align.align_char_times("10³⁴", tokens(wrong), 2)

    def test_multichar_word_only_has_word_precision(self):
        token = {"word": "嘴根", "startTime": .3, "endTime": .8}
        result = align.flatten_tts_words([{"words": [token]}], .1, 2)
        self.assertAlmostEqual(result[0][2], .7)
        self.assertAlmostEqual(result[1][1], .2)

    def test_invalid_timestamps_are_not_converted_to_zero(self):
        for word in [{"word": "嘴"}, {"word": "嘴", "startTime": .4, "endTime": .1},
                     {"word": "嘴", "startTime": float("nan"), "endTime": .2}]:
            with self.subTest(word=word), self.assertRaises(ValueError):
                align.flatten_tts_words([{"words": [word]}], 0, 1)

    def test_out_of_order_timestamps(self):
        with self.assertRaises(ValueError):
            align.align_char_times("嘴把", [("嘴", .6, .7), ("把", .1, .3)], 1)

    def test_no_valid_duration(self):
        with self.assertRaises(ValueError):
            align.align_char_times("嘴把", [("嘴", 0., 0.), ("把", 0., 0.)], 1)

class SubtitleBoundaryTests(unittest.TestCase):
    def split(self, words, width):
        clocks = [(i, i+1) for i, word in enumerate(words) for _ in word]
        return align.split_segment_to_clean_subs("".join(words), clocks, 7, 0, width-2, width)

    def test_phrase_with_one_clock_is_not_divided_between_captions(self):
        words = ["先看壶口上", "下两边", "的走向再看把根"]
        subs = self.split(words, 10)
        self.assertEqual("".join(s["text"] for s in subs), "".join(words))
        self.assertEqual(len(subs), 2)
        self.assertEqual(subs[0]["end"], subs[1]["start"])

    def test_no_legal_boundary(self):
        for words in [["这段只有整句的起止时间"], ["1234567890123456789"]]:
            with self.subTest(words=words), self.assertRaisesRegex(ValueError, "词界"):
                self.split(words, 8)

    def test_short_caption_merge_respects_project_limit(self):
        text = "再看，下边那条线走得更远"
        times = [(i/10, (i+1)/10) for i in range(len(text))]
        result = align.split_segment_to_clean_subs(text, times, 7, 0, 9, 10)
        self.assertTrue(all(align.visual_len(s["text"]) <= 10 for s in result))

class CueTests(unittest.TestCase):
    def positions(self, text, phrases):
        pats = [dict(key=str(i), phrase=p, segId=1) for i,p in enumerate(phrases)]
        return align.cue_offsets(pats, {1: text})

    def test_real_repeated_phrase(self):
        text = "起初，左图在画面的两侧，标了刻度。切换到右图，画面的两侧，标的是日期。"
        phrases = ["起初", "左图在画面的两侧", "标了刻度", "切换到右图", "画面的两侧", "标的是日期"]
        self.assertEqual(self.positions(text, phrases)["4"], text.rindex("画面的两侧"))

    def test_repeated_key_rejected(self):
        with self.assertRaises(ValueError):
            align.cue_offsets([dict(key="x", phrase="嘴", segId=1)]*2, {1: "嘴"})

    def test_adjacent_identical_phrases(self):
        self.assertEqual(self.positions("看，看。", ["看", "看"]), {"0": 0, "1": 2})

    def test_unique_unordered_keys(self):
        self.assertEqual(self.positions("看嘴，再看把。", ["把", "嘴"]), {"0": 5, "1": 1})

    def test_repeated_phrase_in_sparse_list_warns(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = self.positions("图例，图例说明。", ["图例"])
        self.assertEqual(result, {"0": 0})
        self.assertIn("图例", stderr.getvalue())
        self.assertIn("0, 3", stderr.getvalue())

    def test_missing_or_empty_phrase(self):
        for phrase in ["", "背面"]:
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                self.positions("正面", [phrase])

class OutputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.block = dict(id=1, raw_audio="original.wav", words_json="words.json", norm_wav="block.wav",
                          segments=[dict(segId=1, shown="嘴口")])
        self.config = dict(fps=29.97, blocks=[self.block], output_wav="track.wav", output_srt="字幕.srt",
                           output_timing="timing.json", cue_patterns=[dict(segId=1, phrase="口", key="tip")])
        words = [{"words": [{"word": "嘴", "startTime": .1, "endTime": .5},
                            {"word": "口", "startTime": .75, "endTime": .95}]}]
        (self.root / "words.json").write_text(json.dumps(words))
        for file in ["original.wav", "block.wav", "track.wav", "timing.json", "字幕.srt"]:
            (self.root / file).write_text("previous")

    def process(self):
        cfg = self.root / "manifest.json"
        cfg.write_text(json.dumps(self.config))
        def render(cmd, **kwargs):
            Path(cmd[-1]).write_text("new audio")
        with patch.object(align.subprocess, "run", side_effect=render), \
                patch.object(align, "detect_speech_bounds", return_value=(0., 1.)), \
                patch.object(align, "probe_duration", return_value=1.), \
                contextlib.redirect_stdout(io.StringIO()):
            return align.process_manifest(cfg)

    def test_do_not_split_one_word_between_two_segments(self):
        self.block["segments"] = [dict(segId=2, shown="嘴"), dict(segId=1, shown="口")]
        words = [{"words": [{"word": "嘴口", "startTime": .1, "endTime": .9}]}]
        (self.root / "words.json").write_text(json.dumps(words))
        with self.assertRaisesRegex(ValueError, "词界"):
            self.process()
        self.assertEqual((self.root / "字幕.srt").read_text(), "previous")

    def test_minimum_display_time_does_not_shift_the_next_word(self):
        self.block["segments"] = [dict(segId=2, shown="嘴"), dict(segId=1, shown="口")]
        words = [{"words": [{"word": "嘴", "startTime": .1, "endTime": .18},
                            {"word": "口", "startTime": .18, "endTime": .5}]}]
        (self.root / "words.json").write_text(json.dumps(words))
        self.assertEqual(self.process(), 0)
        doc = json.loads((self.root / "timing.json").read_text())
        first, second = doc["blocks"][0]["subs"]
        self.assertEqual(first["end"], second["start"])
        self.assertEqual(second["start"], doc["cues"]["tip"]["time"])

    def test_fractional_fps(self):
        self.assertEqual(self.process(), 0)
        timing = json.loads((self.root / "timing.json").read_text())
        self.assertEqual(timing["fps"], 29.97)
        self.assertEqual(timing["totalFrames"], round(timing["totalDuration"] * 29.97))
        self.assertEqual((self.root / "block.wav").read_text(), "new audio")

    def test_drift_does_not_replace_previous_outputs(self):
        self.block["segments"][0]["shown"] = "壶口"
        with self.assertRaises(ValueError):
            self.process()
        for file in ["original.wav", "block.wav", "track.wav", "timing.json", "字幕.srt"]:
            self.assertEqual((self.root / file).read_text(), "previous")

    def test_do_not_replace_source_or_reuse_output_path(self):
        for target in ["track.wav", "words.json", "original.wav"]:
            self.block["norm_wav"] = target
            with self.assertRaises(ValueError):
                self.process()
        self.assertEqual((self.root / "original.wav").read_text(), "previous")

    def test_newer_calibration_is_not_overwritten(self):
        original_build = align._build_tracks
        def update_during_build(cfg, folder):
            summary = original_build(cfg, folder)
            (self.root / "timing.json").write_text("newer calibration")
            return summary
        with patch.object(align, "_build_tracks", side_effect=update_during_build):
            with self.assertRaises(RuntimeError):
                self.process()
        self.assertEqual((self.root / "timing.json").read_text(), "newer calibration")
        self.assertEqual((self.root / "track.wav").read_text(), "previous")

    def test_replace_failure_does_not_mix_old_and_new_outputs(self):
        (self.root / "timing.json").unlink()
        real_replace = Path.replace
        def fail_once(source, target):
            if Path(target).name == "字幕.srt":
                raise PermissionError("test: read-only sidecar")
            return real_replace(source, target)
        with patch.object(Path, "replace", fail_once):
            with self.assertRaises(PermissionError):
                self.process()
        self.assertFalse((self.root / "timing.json").exists())
        for f in ("block.wav", "track.wav", "字幕.srt"):
            self.assertEqual((self.root / f).read_text(), "previous")

if __name__ == "__main__":
    unittest.main()
