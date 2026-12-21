import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from context import Module
from experiment import execute, prepare, run_one
from scoring import CASES


class ContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = Module()
        cls.cases = [json.loads(line) for line in CASES.read_text(encoding="utf8").splitlines()]
        cls.batch = prepare(cls.module, cls.cases)

    def test_preprocessor_variant(self):
        self.assertIn(1140, self.module.lines)
        self.assertNotIn(1260, self.module.lines)
        self.assertNotIn(1344, self.module.lines)
        self.assertIn(1491, self.module.lines)

    def test_pressure_overwrites_before_return(self):
        self.assertEqual(
            self.module.assignments_before(1200, "pressure"),
            [1180, 1181, 1184, 1188, 1192, 1197],
        )
        self.assertEqual(
            self.module.last_writes_before_return(1200, "pressure"),
            [1184, 1188, 1192, 1197],
        )

    def test_last_writes_across_branches(self):
        for line, symbol, expected in [
            (1152, "temperature", [1141, 1145, 1149]),
            (1238, "humidity", [1227, 1231, 1235]),
            (1548, "settings_changed", [1540, 1545]),
        ]:
            with self.subTest(line=line, symbol=symbol):
                self.assertEqual(self.module.last_writes_before_return(line, symbol), expected)

    def test_last_writes_require_matching_return(self):
        self.assertIsNone(self.module.last_writes_before_return(1184, "pressure"))
        self.assertIsNone(self.module.last_writes_before_return(1200, "var1"))

    def test_last_writes_decline_loops(self):
        for line in (548, 707):  # for, do...while
            with self.subTest(line=line):
                self.assertIsNone(self.module.last_writes_before_return(line, "rslt"))

    def test_evidence_visible_and_question_unchanged(self):
        self.assertEqual(len(self.cases), 12)
        self.assertEqual(len({case["id"] for case in self.cases}), 12)
        for case, (a, baseline), (b, candidate) in zip(
                self.cases, self.batch["baseline"], self.batch["candidate"], strict=True):
            with self.subTest(case=case["id"]):
                self.assertEqual((a, b), (case["id"], case["id"]))
                self.assertEqual(baseline[0], candidate[0])
                self.assertEqual(baseline[1]["content"].splitlines()[0],
                                 candidate[1]["content"].splitlines()[0])
                for messages in [baseline, candidate]:
                    visible = set(map(int, re.findall(r"^(\d+) \|", messages[1]["content"], re.M)))
                    self.assertTrue({case["line"], *case["expected_lines"]} <= visible)

    def test_labels_do_not_enter_retrieval(self):
        unlabeled = [{k: row[k] for k in ("id", "line", "symbol", "question")} for row in self.cases]
        self.assertEqual(self.batch, prepare(self.module, unlabeled))

    def test_candidate_symbol_filter(self):
        # D03 и N01 проверяют разные имена в одной и той же строке 1050.
        for case_id, raw_lines, found, expected in [
            ("D03", [1048, 1049], True, [1048, 1049]),
            ("N01", [1048, 1049], False, []),
            ("N02", [1140], False, []),
        ]:
            with self.subTest(case=case_id):
                row = next(c for c in self.cases if c["id"] == case_id)
                answer = {"lines": raw_lines.copy()}
                with patch("experiment.openrouter", return_value=answer) as request:
                    _, pred = run_one(self.module, row, "candidate", model="mock")

                request.assert_called_once()
                self.assertIs(pred["symbol_found"], found)
                self.assertEqual(pred["raw_lines"], raw_lines)
                self.assertEqual(pred["lines"], expected)

    def test_baseline_keeps_model_answer(self):
        row = next(c for c in self.cases if c["id"] == "N01")
        with patch("experiment.openrouter", return_value={"lines": [1038]}):
            _, pred = run_one(self.module, row, "baseline", model="mock")

        self.assertEqual(pred["lines"], [1038])
        self.assertNotIn("symbol_found", pred)
        self.assertNotIn("raw_lines", pred)

    def test_mock_failure_cannot_be_a_release(self):
        with TemporaryDirectory() as work, patch("experiment.openrouter", side_effect=RuntimeError("timeout")):
            run = Path(work) / "run"
            with self.assertRaises(RuntimeError):
                execute(self.cases, self.module, "mock", "ignored", run)
            self.assertFalse((run / "comparison.json").exists())

    def test_mock_empty_predictions_block_release(self):
        with TemporaryDirectory() as work, patch("experiment.openrouter", return_value={"lines": [], "model": "mock"}):
            run = Path(work) / "run"
            self.assertEqual(execute(self.cases, self.module, "mock", "ignored", run), 1)
            result = json.loads((run / "comparison.json").read_text())
            self.assertFalse(result["candidate"]["passed"])
            self.assertGreater(result["baseline"]["fn"], 0)
