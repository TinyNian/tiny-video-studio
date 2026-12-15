"""检验改稿后保留了哪些事实关系，提醒供人复核，不能当成史料裁决。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import script_deai_gate as gate

class NarrativeTests(unittest.TestCase):
    def compare(self, before, after):
        common = "把照片放到一起，我们只把两张原图调到一样宽。"
        report = gate.run_diff(common + before, common + after)
        self.assertFalse(report["diff_fails"])
        return {item["rule"]: item["msg"] for item in report["diff_warns"]}

    def test_notation_and_numeric_value(self):
        for text, spoken in [("10³⁴", "十的三十四次方"), ("10⁻³", "十的负三次方"),
                             ("1/2", "二分之一"), ("10³⁴", "1 后面 34 个 0"), ("10³⁴", "一后面三十四个零")]:
            self.assertEqual(gate.normalize_numbers(text), gate.normalize_numbers(spoken))
        for a, b in [("10³⁴", "10³⁵"), ("1/2", "2/1"), ("10⁻³", "10³")]:
            prefix = "对照同一份资料，重新检查上一段提到的数量。这里写的是"
            result = gate.run_diff(prefix+a+"。", prefix+b+"。", track="shown")
            self.assertIn("fact_loss", [x["rule"] for x in result["diff_fails"]])

    def test_two_names_exchanged(self):
        a = "原图送到编辑部，由甲组题字。另一幅插图由乙队绘制。"
        b = a.replace("由甲组题字", "由乙队题字").replace("由乙队绘制", "由甲组绘制")
        w = self.compare(a, b)
        self.assertIn("甲组", w["fragment_exchange"])
        self.assertIn("乙队", w["fragment_exchange"])

    def test_direction_exchanged(self):
        a = "上边这条线先落下去。下边那条线走得更远。"
        b = "下边这条线先落下去。上边那条线走得更远。"
        self.assertIn("fragment_exchange", self.compare(a, b))

    def test_years_still_present_but_reassigned(self):
        a = "第一件展品完成于一八四七年。换一件展品看看。一九四八年，第二件展品完成。"
        b = a.replace("一八四七", "甲").replace("一九四八", "一八四七").replace("甲", "一九四八")
        w = self.compare(a, b)
        self.assertIn("1847", w["fact_context_changed"])

    def test_source_deleted(self):
        a = "按展览图录的说法，这件展品改过底座，后来才加上题字。"
        self.assertIn("展览图录", self.compare(a, a.split("，", 1)[1])["source_context_changed"])

    def test_wording_only(self):
        w = self.compare("读起来像是一句养生的叮嘱。", "读着像一句养生的叮嘱。")
        self.assertFalse({"fragment_exchange", "fact_context_changed", "source_context_changed"} & w.keys())

    def test_deleted_evidence_in_context(self):
        a = "这件展品的底座由另一家工坊制作。底部留下了工坊的印记。再看下一个例子。"
        b = a.replace("底部留下了工坊的印记。", "")
        review = gate.edit_context(a, b, "spoken")
        self.assertIn("另一家工坊", review)
        self.assertIn("- 底部留下", review)
        self.assertIn("再看下一个", review)
        self.assertFalse(gate.edit_context(a, a, "spoken"))

    def test_track_reading_identifies_only_the_row_that_changed(self):
        table = ("|段号|字幕文本|配音文本|\n|---|---|---|\n"
                 "|一|2006 年观察到自旋 1/2|二零零六年观察到自旋二分之一|\n"
                 "|二|共计 10³⁴ 颗|共计十的三十四次方颗|")
        self.assertEqual(gate.track_warnings(table), [])
        for bad in [table.replace("10³⁴", "10³⁵"), table.replace("共计十", "不是十")]:
            warning, = gate.track_warnings(bad)
            self.assertIn("第 2 行正文", warning["msg"])
            self.assertEqual(warning["rule"], "track_reading")
        blank = table.replace("2006 年观察到自旋 1/2", "")
        self.assertEqual(gate.track_warnings(blank)[0]["rule"], "track_cell")
        self.assertNotIn("track_cell", [q["rule"] for q in gate.run_lint(blank)["warns"]])

    def test_tracks_do_not_bleed(self):
        a = "|段号|配音文本|字幕文本|\n|---|---|---|\n|一|先看嘴根怎么接上去。|再看壶把的外弧。|"
        b = a.replace("嘴根", "嘴口")
        self.assertIn("嘴根", gate.edit_context(a, b, "spoken"))
        self.assertFalse(gate.edit_context(a, b, "shown"))

if __name__ == "__main__":
    unittest.main()
