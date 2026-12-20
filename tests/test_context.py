import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from context import Module
from experiment import execute, prepare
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
