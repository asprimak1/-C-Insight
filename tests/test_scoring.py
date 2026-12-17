"""Synthetic gate checks, independent of any model output or project dataset."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import scoring


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.cases = [
            {"id": "a", "expected_lines": [1, 2, 2, 3, 4]},
            {"id": "b", "expected_lines": [1]},
            {"id": "invalid", "expected_lines": []},
        ]
        self.predictions = [
            {"id": "invalid", "lines": []},
            {"id": "b", "lines": [1]},
            {"id": "a", "lines": [1, 1, 2, 3]},
        ]

    def test_micro_recall_at_threshold_and_duplicates(self):
        result = scoring.score(self.cases, self.predictions)
        self.assertTrue(result["passed"])
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (4, 0, 1))
        self.assertEqual(result["recall"], 0.8)
        self.assertEqual(result["errors"], [{"id": "a", "extra_lines": [], "missing_lines": [4]}])
        self.predictions[1]["lines"] = []
        self.assertFalse(scoring.score(self.cases, self.predictions)["passed"])

    def test_unverified_line_and_required_abstention(self):
        self.cases[0]["expected_lines"] = list(range(1, 19))
        self.predictions[2]["lines"] = list(range(1, 19)) + [9999]
        result = scoring.score(self.cases, self.predictions)
        self.assertTrue(result["passed"])
        self.assertEqual(result["precision"], 0.95)
        self.assertEqual(result["errors"][0]["extra_lines"], [9999])
        self.predictions[2]["lines"].append(9998)
        self.assertFalse(scoring.score(self.cases, self.predictions)["passed"])
        self.predictions[2]["lines"] = list(range(1, 19))
        self.predictions[0]["lines"] = [9999]
        result = scoring.score(self.cases, self.predictions)
        self.assertEqual(result["precision"], 0.95)
        self.assertFalse(result["refusals_ok"])
        self.assertFalse(result["passed"])

    def test_empty_answers_never_pass(self):
        for p in self.predictions:
            p["lines"] = []
        result = scoring.score(self.cases, self.predictions)
        self.assertEqual((result["precision"], result["recall"]), (0, 0))
        self.assertFalse(result["passed"])
        self.assertFalse(scoring.score([self.cases[-1]], [self.predictions[0]])["passed"])

    def test_invalid_records(self):
        p = self.predictions
        for rows in (None, {}, p[:2], p + [p[0]], p + [{"id": "d", "lines": []}],
                     [False], [{}], [{"id": 1, "lines": []}], [{"id": " ", "lines": []}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                scoring.score(self.cases, rows)
        for lines in (None, 5, "1", [True], [0], [-1], [1.0], ["1"]):
            p[1]["lines"] = lines
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                scoring.score(self.cases, p)
        with self.assertRaises(ValueError):
            scoring.score(self.cases * 2, [])

    def test_cli_status_and_json(self):
        for records, status in ((self.predictions, 0), (self.predictions[:2], 2),
                                ([dict(p, lines=[]) for p in self.predictions], 1)):
            stream = io.StringIO()
            with patch.object(scoring, "_read", side_effect=[self.cases, records]), redirect_stdout(stream):
                self.assertEqual(scoring.main(["demo.jsonl"]), status)
            self.assertIn("error" if status == 2 else "passed", json.loads(stream.getvalue()))


if __name__ == "__main__":
    unittest.main()
