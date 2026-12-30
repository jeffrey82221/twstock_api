import os
import shutil
import tempfile
import unittest

from verify_questions import pr_report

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


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


OLD_LEDGER = """## Issues

| ID | 嚴重度 | 維度 | 層級 | 標題 | 狀態 | 發現於 | 修復 commit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [I001](issues/I001-a.md) | S1 | 及時性 | L1 | 前視 | diagnosed | Q001 | — |
| [I002](issues/I002-b.md) | S3 | 完整性 | L1 | 缺列 | closed | Q001 | `abc` |

## 維度矩陣（pop 表 × DAMA 維度）

| pop 表 | 策略 | 完整 | 唯一 | 及時 | 有效 | 準確 | 一致 | 精確 | 可取得 | 合理 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `t1` | x | Q001-C1 ✓ | 剖析 | Q001-C2 ✓ | — | — | — | — | — | — |
| `t2` | x | — | — | — | — | — | — | — | — | — |

## 剖析基線
"""

OLD_CARD = """status: passing
### C1 completeness — a
### C2 timeliness — 其實是時點正確
### C3 timeliness — 真的及時
### C4 mystery-tag — 不認得
## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-01-01 | FAIL | [run](../runs/r.md) | |
"""

OLD_RUN = """## 斷言結果
| C1 completeness | PASS | 0 |
| C2 timeliness | FAIL | 3 |
| C3 timeliness | PASS | 0 |
## 其他
"""


class MeasureTest(unittest.TestCase):
    """舊版格式用 head 的分類重算（與 quality_summary.py 同口徑）。"""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        write(self.root, "LEDGER.md", OLD_LEDGER)
        write(self.root, "questions/Q001-x.md", OLD_CARD)
        write(self.root, "runs/r.md", OLD_RUN)
        self.ref = {"pit": {("Q001", "C2")}, "na": {("`t2`", "合理")}, "issue_dims": {"I001": "時點正確性"}}

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_counts_with_head_classification(self):
        dims = pr_report.measure(self.root, self.ref)
        self.assertEqual(dims["完整性"]["assertions"], 1)
        self.assertEqual(dims["時點正確性"]["assertions"], 1)  # C2 timeliness → head 是 point-in-time
        self.assertEqual(dims["及時性"]["assertions"], 1)
        self.assertEqual((dims["時點正確性"]["passed"], dims["時點正確性"]["failed"]), (0, 1))
        self.assertEqual(sum(d["assertions"] for d in dims.values()), 3)  # 不認得的標籤略過
        # I001 用 head 的維度（時點正確性）、舊版的狀態與嚴重度
        self.assertEqual((dims["時點正確性"]["open"], dims["時點正確性"]["burden"]), (1, 8))
        self.assertEqual((dims["及時性"]["open"], dims["完整性"]["fixed"]), (0, 1))

    def test_matrix_by_header_with_head_na_mask(self):
        dims = pr_report.measure(self.root, self.ref)
        self.assertEqual((dims["完整性"]["cov"], dims["完整性"]["cov_total"]), (1, 2))
        self.assertEqual((dims["合理性"]["cov"], dims["合理性"]["cov_total"]), (0, 1))  # t2 合理 在 head 是 N/A
        self.assertNotIn("cov", dims["時點正確性"])  # 舊矩陣沒有這欄


class RoundsTest(unittest.TestCase):
    def test_round_of(self):
        self.assertEqual(pr_report.round_of("robot: [verify] 第 106 輪 — x"), 106)
        self.assertEqual(pr_report.round_of("robot: 指令7 第8輪 — 補第 7 輪漏掉的"), 8)
        self.assertIsNone(pr_report.round_of("robot: [fix] I046 — x"))

    def test_last_commit_per_round_and_no_going_back(self):
        log = [("a", "指令 7 — 第 1 輪之前"), ("b", "指令7 第1輪"), ("c", "[fix] I001"), ("d", "指令7 第2輪"),
               ("e", "[fix] 第 1 輪開的 I001"), ("f", "第 3 輪")]
        self.assertEqual(pr_report.rounds_from_log(log), {1: "c", 2: "e", 3: "f"})

    def test_series_skips_leading_missing_and_carries_forward_gaps(self):
        points = [(1, "a", {}), (2, "b", {"x": 1}), (3, "c", {}), (4, "d", {"x": 3})]
        self.assertEqual(pr_report.series(points, lambda d: d["x"]), [(2, 1), (3, 1), (4, 3)])


class ChartTest(unittest.TestCase):
    def test_numeric_round_axis_and_strong_line(self):
        out = pr_report.chart("斷言數", [(3, 1), (4, 2.5), (5, 4)], 0, 10, "條")
        self.assertIn('x-axis "輪" 3 --> 5', out)  # 數值軸：每輪一個值，點落在正確輪次
        self.assertIn("line [1, 2.5, 4]", out)
        self.assertIn('"plotColorPalette": "#1f6feb"', out)
        self.assertIn("stroke-width:3.5px", out)

    def test_charts_are_never_inside_a_table(self):
        """A phone does not show a chart in a table cell. Mermaid needs an empty line around its block."""
        one = pr_report.chart("a", [(1, 1), (2, 2)], 0, 5, "條", size=pr_report.SMALL)
        out = pr_report.stack([one, one])
        self.assertNotIn("<t", out)
        self.assertEqual(out.count("```mermaid"), 2)
        self.assertIn("```\n\n**a**\n\n```mermaid", out)
        self.assertNotIn('title "a"', out)
        self.assertIn('title "a"', pr_report.chart("a", [(1, 1), (2, 2)], 0, 5, "條"))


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
