from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("run_series", ROOT / "scripts" / "run_series.py")
RUN_SERIES = importlib.util.module_from_spec(SPEC)
sys.modules["run_series"] = RUN_SERIES
SPEC.loader.exec_module(RUN_SERIES)


def completed(stdout: str, stderr: str = "") -> mock.Mock:
    return mock.Mock(stdout=stdout, stderr=stderr, returncode=0)


class RunSeriesTests(unittest.TestCase):
    def test_series_ids(self) -> None:
        self.assertEqual(RUN_SERIES.series_ids("x", 2, 3), ["x-rep2", "x-rep3", "x-rep4"])
        for bad in ("", "a b", "../x"):
            with self.assertRaises(ValueError):
                RUN_SERIES.series_ids(bad, 1, 1)
        with self.assertRaises(ValueError):
            RUN_SERIES.series_ids("x", 0, 1)

    def test_runs_in_order_and_passes_arguments(self) -> None:
        ok = json.dumps({"ok": True, "promotion_gate": "pass",
                         "preference_votes_on_improvement_cases": {"treatment": 1, "baseline": 0, "tie": 0}})
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok)) as run:
            reports = RUN_SERIES.run_series("b", 1, 2, ["--engine", "codex"])
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual([c[c.index("--campaign-id") + 1] for c in commands], ["b-rep1", "b-rep2"])
        self.assertTrue(all(c[-2:] == ["--engine", "codex"] for c in commands))
        self.assertEqual(len(reports), 2)

    def test_stops_after_first_failure(self) -> None:
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed("", "boom")) as run:
            reports = RUN_SERIES.run_series("b", 1, 3, [])
        self.assertEqual(run.call_count, 1)
        self.assertFalse(reports[0]["ok"])

    def test_main_rejects_campaign_id_and_reports(self) -> None:
        self.assertEqual(RUN_SERIES.main(["b", "--", "--campaign-id", "z"]), 1)
        ok = json.dumps({"ok": True, "promotion_gate": "fail"})
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok)):
            self.assertEqual(RUN_SERIES.main(["b", "--count", "2", "--", "--engine", "claude"]), 0)


if __name__ == "__main__":
    unittest.main()
