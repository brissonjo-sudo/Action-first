from __future__ import annotations

import contextlib
import io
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


def completed(stdout: str, stderr: str = "", returncode: int = 0) -> mock.Mock:
    return mock.Mock(stdout=stdout, stderr=stderr, returncode=returncode)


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

    def test_documented_cli_count_and_resume_start(self) -> None:
        ok = json.dumps({"ok": True, "promotion_gate": "fail"})
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok, returncode=2)) as run:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(RUN_SERIES.main([
                    "b", "--count", "2", "--start", "3", "--",
                    "--engine", "claude", "--resume",
                ]), 0)
        self.assertEqual([r["campaign_id"] for r in json.loads(out.getvalue())["runs"]], ["b-rep3", "b-rep4"])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0][-3:], ["--engine", "claude", "--resume"])

    def test_rejects_id_overrides_and_imported_witnesses_before_any_run(self) -> None:
        for arguments in (
            ["--campaign-id", "z"], ["--campaign-id=z"], ["--camp=z"],
            ["--reuse-baseline-from", "old"], ["--reuse-base=old"],
        ):
            with self.subTest(arguments=arguments), contextlib.redirect_stdout(io.StringIO()):
                with mock.patch.object(RUN_SERIES.subprocess, "run") as run:
                    self.assertEqual(RUN_SERIES.main(["b", "--", *arguments]), 1)
                    run.assert_not_called()

    def test_stops_on_incoherent_process_status(self) -> None:
        ok = json.dumps({"ok": True, "promotion_gate": "pass"})
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok, returncode=1)) as run:
            reports = RUN_SERIES.run_series("b", 1, 2, [])
        self.assertEqual(run.call_count, 1)
        self.assertFalse(reports[0]["ok"])

    def test_schema_5_exit_code_follows_the_barrier(self) -> None:
        # Barrière historique en échec, barrière comparative en succès : code 0 attendu.
        ok = json.dumps({"ok": True, "promotion_gate": "fail", "barrier": {"campaign_result": "pass"}})
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok, returncode=0)):
            reports = RUN_SERIES.run_series("b", 1, 2, [])
        self.assertEqual([r["ok"] for r in reports], [True, True])
        with mock.patch.object(RUN_SERIES.subprocess, "run", return_value=completed(ok, returncode=2)) as run:
            reports = RUN_SERIES.run_series("b", 1, 2, [])
        self.assertEqual(run.call_count, 1)
        self.assertIn("incohérents", reports[0]["error"])


if __name__ == "__main__":
    unittest.main()
