import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from context import Module
from experiment import run_one
from replay import SOURCE_RUN, replay
from scoring import CASES


class ReplayTests(unittest.TestCase):
    def test_replay_matches_candidate_without_labels(self):
        cases = {row["id"]: row for row in map(json.loads, CASES.read_bytes().splitlines())}
        saved = (SOURCE_RUN / "candidate.jsonl").read_bytes().splitlines()
        module = Module()
        with TemporaryDirectory() as work:
            dst = Path(work) / "v2"
            report = replay(SOURCE_RUN, dst)
            self.assertTrue(report["passed"])
            self.assertEqual((report["tp"], report["fp"], report["fn"]), (25, 0, 2))
            results = (dst / "candidate.jsonl").read_bytes().splitlines()
            for original, result in zip(map(json.loads, saved), map(json.loads, results), strict=True):
                with self.subTest(case=original["id"]):
                    case = cases[original["id"]]
                    row = {key: case[key] for key in ("id", "line", "symbol", "question")}
                    with patch("experiment.openrouter", return_value=original):
                        _, prediction = run_one(module, row, "candidate", model="mock")
                    self.assertEqual(result["raw_lines"], original["lines"])
                    self.assertEqual(result["lines"], prediction["lines"])
                    self.assertEqual(result["source_trace_id"], original["trace_id"])

    def test_replay_is_repeatable(self):
        with TemporaryDirectory() as work:
            dst = Path(work) / "v2"
            replay(SOURCE_RUN, dst)
            first = {p.name: p.read_bytes() for p in dst.iterdir()}
            replay(SOURCE_RUN, dst)
            self.assertEqual(first, {p.name: p.read_bytes() for p in dst.iterdir()})
            self.assertEqual(json.loads(first["metadata.json"])["api_calls"], 0)

    def test_changed_request_stops_replay_before_writing(self):
        with TemporaryDirectory() as work, patch.object(Module, "messages", return_value=[]):
            dst = Path(work) / "v2"
            with self.assertRaisesRegex(ValueError, "Запрос изменился"):
                replay(SOURCE_RUN, dst)
            self.assertFalse(dst.exists())
