"""检查共享入口及本地引用，不模拟模型选路。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "SKILL.md"


class WorkflowTest(unittest.TestCase):
    def test_stage_order(self):
        self.assertEqual(re.findall(r"^## (.+)$", ENTRY.read_text(), re.M), [
            "1 选题与表达意图", "2 美术资产与风格实验", "3 文案与镜头设计",
            "4 制作与技术检查", "5 审查与交付",
        ])

    def test_local_references(self):
        pending = [ENTRY]
        seen = set()
        while pending:
            page = pending.pop()
            if page in seen:
                continue
            seen.add(page)
            text = page.read_text()
            for path in re.findall(r"\]\(([^)#]+)", text):
                if "://" in path:
                    continue
                target = (page.parent / path).resolve()
                self.assertTrue(target.is_file(), (page, path))
                if target.suffix == ".md":
                    pending.append(target)
            for script in re.findall(r'\$V/(scripts/[\w-]+\.py)', text):
                self.assertTrue((ROOT / script).is_file(), script)
        self.assertFalse(set((ROOT / "methods").glob("*.md")) - seen)
        # 器物造型的镜头复核引用仍指向这个文件。
        self.assertIn(ROOT / "modules/04-visual-qa-inspector/SKILL.md", seen)

    def test_case_coverage(self):
        cases = json.loads((ROOT / "evals/trigger_cases.json").read_text())["cases"]
        self.assertEqual(len(cases), len({c["id"] for c in cases}))
        paths = []
        for case in cases:
            if case.get("must_not_trigger") == "video-studio":
                self.assertNotIn("expected_stages", case)
                continue
            stages = case["expected_stages"]
            self.assertTrue(stages and set(stages) <= set(range(1, 6)), case)
            self.assertEqual(stages, sorted(set(stages)), case)
            paths.append(stages)
        self.assertIn([1, 2, 3, 4, 5], paths)
        for stage in range(1, 6):
            self.assertIn([stage], paths)
