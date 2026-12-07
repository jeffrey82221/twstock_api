import unittest

from verify_questions import pr_report

DOC = """# x

## 4. 總結

### 4.1 各維度現況一覽

| 維度 | 斷言數 | 表覆蓋 | 覆蓋缺口 | 最近結果 ✓／✗ | Issue（已修／未結） | 未結負擔 | 缺陷產出率 | 後果係數 | 出題分數 | 先修？ |
| --- | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | --- |
| 準確性 | 68 | 16／17 | 6% | 63／2 | 5（3／2） | 10 | 7% | 4 | **0.41** | 是 |
| 唯一性 | 43 | 20／20 | 0% | 43／0 | 3 | 0 | 7% | 3 | **0.00** |  |
| 不是維度 | 1 | 1／1 | 0% | 1／0 | 0 | 0 | 0% | 1 | 0 |  |

### 4.2 其他
| 維度 | 斷言數 |
"""

LEDGER_BASE = """## Issues

| ID | 嚴重度 | 維度 | 層級 | 標題 | 狀態 | 發現於 | 修復 commit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [I001](issues/I001-a.md) | S1 | 一致性 | L1 | 舊的已修 | closed | [Q002](questions/Q002-x.md) | 指令 5 |
| [I002](issues/I002-b.md) | S2 | 完整性 | L1 | 會在 PR 裡修 | diagnosed | Q003 | — |

## 維度矩陣
"""

LEDGER_HEAD = LEDGER_BASE.replace(
    "| 會在 PR 裡修 | diagnosed | Q003 | — |", "| 會在 PR 裡修 | closed（方案 A，見 [I001](issues/I001-a.md)） | Q003 | `abc1234` |"
).replace(
    "\n\n## 維度矩陣",
    "\n| [I003](issues/I003-c.md) | S3 | 準確性 | L0 | 新開的 | diagnosed | Q004 | — |\n\n## 維度矩陣",
)


class ParseDimensionsTest(unittest.TestCase):
    def test_reads_section_4_1_columns(self):
        dims = pr_report.parse_dimensions(DOC)
        self.assertEqual(set(dims), {"準確性", "唯一性"})
        self.assertEqual(
            dims["準確性"],
            {"assertions": 68, "cov": 16, "cov_total": 17, "passed": 63, "failed": 2, "issues": 5, "fixed": 3, "open": 2, "burden": 10},
        )
        self.assertEqual(dims["唯一性"]["issues"], 3)
        self.assertEqual(dims["唯一性"]["open"], 0)

    def test_missing_table_returns_empty(self):
        self.assertEqual(pr_report.parse_dimensions(None), {})
        self.assertEqual(pr_report.parse_dimensions("## 4. 沒有表\n"), {})


class SeriesTest(unittest.TestCase):
    def test_skips_leading_missing_and_carries_forward_gaps(self):
        points = [("r1", "a", {}), ("r2", "b", {"x": 1}), ("r3", "c", {}), ("r4", "d", {"x": 3})]
        self.assertEqual(pr_report.series(points, lambda d: d["x"]), [("r2", 1), ("r3", 1), ("r4", 3)])

    def test_downsample_keeps_first_and_last(self):
        points = [(f"r{i}", str(i), {}) for i in range(40)]
        kept = pr_report.downsample(points, 18)
        self.assertEqual(len(kept), 18)
        self.assertEqual(kept[0][0], "r0")
        self.assertEqual(kept[-1][0], "r39")

    def test_round_of(self):
        self.assertEqual(pr_report.round_of("robot: [verify] 第 106 輪 — x"), 106)
        self.assertIsNone(pr_report.round_of("robot: [fix] I046 — x"))


class ChartTest(unittest.TestCase):
    def test_x_axis_labels_are_quoted(self):
        # GitHub 的 mermaid 對未加引號的「起點」回 Lexical error，整張圖顯示不出來（PR #82）
        out = pr_report.chart("全部維度：斷言數", [("起點", 1), ("r34", 2.5)], 0, 10, "條")
        self.assertIn('x-axis ["起點", "r34"]', out)
        self.assertIn("line [1, 2.5]", out)


class IssueSectionsTest(unittest.TestCase):
    def test_closed_in_pr_and_open_tables(self):
        text = pr_report.issue_sections(LEDGER_BASE, LEDGER_HEAD, "o/r", "feat")
        fixed, open_ = text.split("## 未結 issue")
        self.assertIn("本 PR 內關閉，1 個", fixed)
        self.assertIn("I002", fixed)
        self.assertNotIn("I001-a.md) | S1", fixed)  # 進 PR 前就已關閉
        self.assertIn("`abc1234`", fixed)
        self.assertIn("方案 A，見 [I001](https://github.com/o/r/blob/feat/verify_questions/issues/I001-a.md)", fixed)
        self.assertIn("（1 個）", open_)
        self.assertIn("[I003](https://github.com/o/r/blob/feat/verify_questions/issues/I003-c.md)", open_)

    def test_no_open_issue(self):
        head = LEDGER_HEAD.replace("| 新開的 | diagnosed |", "| 新開的 | closed |")
        self.assertIn("## 未結 issue（0 個）\n\n無。", pr_report.issue_sections(LEDGER_BASE, head, "o/r", "feat"))

    def test_short_does_not_cut_inside_link(self):
        text = "a" * 10 + "[I001](issues/I001-very-long-name.md)" + "b" * 10
        self.assertEqual(pr_report.short(text, 20), "a" * 10 + "…")


class ReplaceBlockTest(unittest.TestCase):
    BLOCK = f"{pr_report.MARK_START}\n\nNEW\n{pr_report.MARK_END}"

    def test_replaces_between_markers_only(self):
        body = f"intro\n\n{pr_report.MARK_START}\n\nOLD\n{pr_report.MARK_END}\n\n## CI\nok\n"
        self.assertEqual(pr_report.replace_block(body, self.BLOCK), f"intro\n\n{self.BLOCK}\n\n## CI\nok\n")

    def test_replaces_legacy_hand_written_sections(self):
        body = (
            "intro\n\n## 結果\nr\n\n## 資料品質維度的變化（圖）\nold chart\n\n## 已修復的 issue（第 31–106 輪）\nold\n\n"
            "## 未結 issue\n無\n\n## 程式變更\nc\n"
        )
        new = pr_report.replace_block(body, self.BLOCK)
        self.assertNotIn("old", new)
        self.assertLess(new.index("## 結果"), new.index("NEW"))
        self.assertLess(new.index("NEW"), new.index("## 程式變更"))

    def test_appends_before_signature(self):
        body = "intro\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)"
        new = pr_report.replace_block(body, self.BLOCK)
        self.assertLess(new.index("NEW"), new.index("🤖 Generated"))


if __name__ == "__main__":
    unittest.main()
