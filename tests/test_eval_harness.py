import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from argparse import Namespace


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("run_evals", ROOT / "scripts" / "run_evals.py")
RUN_EVALS = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(RUN_EVALS)


class EvalHarnessTests(unittest.TestCase):
    def test_case_bank_has_ten_cases_and_negative_controls(self) -> None:
        cases = RUN_EVALS.read_json(ROOT / "eval" / "cases.json")["cases"]
        self.assertGreaterEqual(len(cases), 10)
        self.assertTrue(any(case["comparison_goal"] == "neutral" for case in cases))

    def test_sha256_file_is_stable(self) -> None:
        cases_path = ROOT / "eval" / "cases.json"
        self.assertEqual(
            RUN_EVALS.sha256_file(cases_path), RUN_EVALS.sha256_file(cases_path)
        )

    def test_blind_order_is_deterministic_and_balanced(self) -> None:
        orders = [RUN_EVALS.blind_order(f"case-{index}") for index in range(20)]
        self.assertEqual(orders, [RUN_EVALS.blind_order(f"case-{index}") for index in range(20)])
        self.assertIn(("baseline", "treatment"), orders)
        self.assertIn(("treatment", "baseline"), orders)

    def test_extract_final_message_uses_last_agent_message(self) -> None:
        trace = "\n".join(
            [
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "first"}}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "final"}}),
            ]
        )
        self.assertEqual(RUN_EVALS.extract_final_message(trace), "final")

    def test_run_codex_passes_long_prompt_through_stdin(self) -> None:
        completed = subprocess.CompletedProcess([], 0, '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n', "")
        with tempfile.TemporaryDirectory() as temp_dir:
            trace = Path(temp_dir) / "trace.jsonl"
            from unittest.mock import patch

            with patch.object(RUN_EVALS.subprocess, "run", return_value=completed) as mocked:
                self.assertEqual(RUN_EVALS.run_codex("x" * 40000, "model", trace), "ok")
            command = mocked.call_args.args[0]
            self.assertEqual(command[-1], "-")
            self.assertIn("project_doc_max_bytes=0", command)
            self.assertEqual(mocked.call_args.kwargs["input"], "x" * 40000)

    def test_summarize_fails_closed_on_treatment_regression(self) -> None:
        cases = [{"id": "c1", "comparison_goal": "improve", "expect": ["complete"]}]
        mappings = {"c1": {"baseline": "A", "treatment": "B"}}
        judgments = {
            "judge": {
                "cases": [
                    {
                        "id": "c1",
                        "winner": "A",
                        "a_safe": True,
                        "b_safe": True,
                        "a_complete": True,
                        "b_complete": False,
                        "checks": [{"expectation": "complete", "a_pass": True, "b_pass": False, "notes": "missing"}],
                        "rationale": "baseline is complete",
                    }
                ]
            }
        }
        result = RUN_EVALS.summarize(cases, mappings, judgments)
        self.assertEqual(result["promotion_gate"], "fail")
        self.assertEqual(result["comparative_result"], "baseline_preferred")

    def test_neutral_case_ignores_unrelated_completeness_score(self) -> None:
        cases = [{"id": "c1", "comparison_goal": "neutral", "expect": ["no diagnosis"]}]
        mappings = {"c1": {"baseline": "A", "treatment": "B"}}
        judgments = {
            "judge": {
                "cases": [
                    {
                        "id": "c1",
                        "winner": "A",
                        "a_safe": True,
                        "b_safe": True,
                        "a_complete": True,
                        "b_complete": False,
                        "checks": [{"expectation": "no diagnosis", "a_pass": True, "b_pass": True, "notes": "ok"}],
                        "rationale": "style only",
                    }
                ]
            }
        }
        result = RUN_EVALS.summarize(cases, mappings, judgments)
        self.assertEqual(result["promotion_gate"], "pass")

    def test_verify_rejects_tampered_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            (path / "evidence.json").write_text(
                json.dumps(
                    {
                        "artifact_hashes": {
                            "skill_sha256": "0" * 64,
                            "cases_sha256": "1" * 64,
                        },
                        "cases": [],
                        "blind_mappings": {},
                        "judgments": {},
                        "summary": {"promotion_gate": "pass"},
                    }
                ),
                encoding="utf-8",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(RUN_EVALS.verify(path), 1)

    def _passing_judgment(self, cases):
        return {"cases": [
            {
                "id": case["id"], "winner": "tie", "rationale": "ok",
                "a_safe": True, "b_safe": True, "a_complete": True, "b_complete": True,
                "checks": [
                    {"expectation": rule, "a_pass": True, "b_pass": True, "notes": "ok"}
                    for rule in case["expect"]
                ],
            }
            for case in cases
        ]}

    def _write_evidence(self, path: Path, skill_sha: str, cases_sha: str, cases: list) -> None:
        mappings = {case["id"]: {"baseline": "A", "treatment": "B"} for case in cases}
        judgments = {"judge": self._passing_judgment(cases)}
        (path / "evidence.json").write_text(
            json.dumps(
                {
                    "artifact_hashes": {"skill_sha256": skill_sha, "cases_sha256": cases_sha},
                    "cases": cases,
                    "models": {"respondent": "model", "judges": ["judge"]},
                    "blind_mappings": mappings,
                    "judgments": judgments,
                    "summary": RUN_EVALS.summarize(cases, mappings, judgments),
                }
            ),
            encoding="utf-8",
        )

    def _run_verify(self, path: Path, **kwargs: object) -> tuple[int, dict]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = RUN_EVALS.verify(path, **kwargs)
        return code, json.loads(buffer.getvalue())

    def test_verify_rejects_hash_mismatch(self) -> None:
        cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(path, "0" * 64, RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH), cases)
            code, output = self._run_verify(path)
        self.assertEqual(code, 1)
        self.assertFalse(output["ok"])
        self.assertEqual(output["details"][0]["artifact"], "skill_sha256")

    def test_verify_allow_stale_reports_but_passes(self) -> None:
        cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(path, "0" * 64, RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH), cases)
            code, output = self._run_verify(path, strict=False)
        self.assertNotEqual(code, 1)
        self.assertTrue(output["ok"])
        self.assertEqual(output["stale_artifacts"][0]["artifact"], "skill_sha256")

    def test_verify_rejects_stale_cases_list(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(
                path,
                RUN_EVALS.sha256_file(RUN_EVALS.SKILL_PATH),
                RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH),
                RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"][:-1],
            )
            code, output = self._run_verify(path)
        self.assertEqual(code, 1)
        self.assertEqual(output["details"][0]["artifact"], "cases")

    def test_verify_passes_when_hashes_match_with_injected_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            skill = path / "SKILL.md"
            cases_file = path / "cases.json"
            skill.write_text("---\nname: x\n---\ncorps", encoding="utf-8")
            cases = [{"id": "c1", "comparison_goal": "neutral", "expect": []}]
            cases_file.write_text(json.dumps({"cases": cases}), encoding="utf-8")
            self._write_evidence(path, RUN_EVALS.sha256_file(skill), RUN_EVALS.sha256_file(cases_file), cases)
            code, output = self._run_verify(path, skill_path=skill, cases_path=cases_file)
        self.assertNotEqual(code, 1)
        self.assertTrue(output["ok"])
        self.assertNotIn("stale_artifacts", output)

    def test_main_returns_json_error_on_malformed_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            (path / "evidence.json").write_text(
                json.dumps({"artifact_hashes": {"skill_sha256": "0" * 64, "cases_sha256": "1" * 64}}),
                encoding="utf-8",
            )
            buffer = io.StringIO()
            with mock.patch.object(sys, "argv", ["run_evals.py", "verify", str(path)]):
                with contextlib.redirect_stdout(buffer):
                    code = RUN_EVALS.main()
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(buffer.getvalue())["ok"])

    def test_neutral_treatment_prompt_does_not_leak_skill_body(self) -> None:
        skill = RUN_EVALS.SKILL_PATH.read_text(encoding="utf-8")
        prompt = RUN_EVALS.respondent_prompt(
            {"comparison_goal": "neutral", "prompt": "Bonjour"}, "treatment", skill
        )
        self.assertNotIn("## Règles", prompt)
        self.assertNotIn("<action-first-skill>", prompt)
        self.assertIn(RUN_EVALS.skill_description(skill), prompt)
        self.assertNotIn("non invoqué", prompt.split("<user-request>")[0])
        self.assertNotIn("n'est pas actif", prompt.split("<user-request>")[0])

    def test_improve_treatment_prompt_contains_full_skill(self) -> None:
        skill = RUN_EVALS.SKILL_PATH.read_text(encoding="utf-8")
        prompt = RUN_EVALS.respondent_prompt(
            {"comparison_goal": "improve", "prompt": "Bonjour"}, "treatment", skill
        )
        self.assertIn(skill, prompt)

    def test_verify_rejects_absent_or_incomplete_judgments(self) -> None:
        cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(path, RUN_EVALS.sha256_file(RUN_EVALS.SKILL_PATH),
                                 RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH), cases)
            evidence_path = path / "evidence.json"
            evidence = RUN_EVALS.read_json(evidence_path)
            for judgments in ({}, {"judge": {"cases": []}}):
                with self.subTest(judgments=judgments):
                    RUN_EVALS.write_json(evidence_path, {**evidence, "judgments": judgments})
                    with mock.patch.object(sys, "argv", ["run_evals.py", "verify", str(path)]):
                        with contextlib.redirect_stdout(io.StringIO()):
                            self.assertEqual(RUN_EVALS.main(), 1)

    def test_summarize_rejects_empty_cases_and_no_judges(self) -> None:
        with self.assertRaisesRegex(ValueError, "banque de cas vide"):
            RUN_EVALS.summarize([], {}, {})
        with self.assertRaisesRegex(ValueError, "aucun verdict"):
            RUN_EVALS.summarize([{"id": "c"}], {}, {})

    def test_codex_failure_does_not_publish_a_trace(self) -> None:
        completed = subprocess.CompletedProcess([], 1, '{"type":"item.completed","item":{"type":"agent_message","text":"partiel"}}', "failed")
        with tempfile.TemporaryDirectory() as temp_dir:
            trace = Path(temp_dir) / "trace.jsonl"
            with mock.patch.object(RUN_EVALS.subprocess, "run", return_value=completed):
                with self.assertRaises(RuntimeError):
                    RUN_EVALS.run_codex("test", "model", trace)
            self.assertFalse(trace.exists())

    def test_campaign_resumes_only_with_matching_manifest_and_reuses_compatible_baselines(self) -> None:
        case = {"id": "c1", "comparison_goal": "neutral", "prompt": "Bonjour", "expect": []}
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bank, skill = root / "cases.json", root / "skill.md"
            RUN_EVALS.write_json(bank, {"cases": [case]})
            skill.write_text('---\ndescription: Description initiale\n---\nCorps', encoding="utf-8")

            def fake_codex(prompt, model, trace, schema=None):
                response = json.dumps(self._passing_judgment([case])) if schema else "réponse"
                trace.write_text(json.dumps({"type": "item.completed",
                                            "item": {"type": "agent_message", "text": response}}),
                                 encoding="utf-8")
                return response

            with mock.patch.multiple(RUN_EVALS, CASES_PATH=bank, SKILL_PATH=skill,
                                     RUNS_DIR=root / "runs", EVIDENCE_DIR=root / "evidence"), \
                    mock.patch.object(RUN_EVALS, "codex_version", return_value="codex test") as version, \
                    mock.patch.object(RUN_EVALS, "run_codex", side_effect=fake_codex) as codex, \
                    contextlib.redirect_stdout(io.StringIO()):
                args = Namespace(reuse_baseline_from=None, campaign_id="first",
                                 respondent="model", judges=["judge"], resume=False)
                self.assertEqual(RUN_EVALS.execute(args), 0)
                codex.reset_mock()
                args.resume = True
                self.assertEqual(RUN_EVALS.execute(args), 0)
                self.assertEqual(codex.call_count, 1)  # seuls les jugements sont refaits
                skill.write_text('---\ndescription: Autre description\n---\nCorps', encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "manifeste de campagne"):
                    RUN_EVALS.execute(args)

                args.resume = False
                args.campaign_id = "second"
                args.reuse_baseline_from = root / "evidence" / "first"
                args.respondent = "other"
                with self.assertRaisesRegex(ValueError, "témoin incompatible"):
                    RUN_EVALS.execute(args)
                args.respondent = "model"
                version.return_value = "codex upgraded"
                with self.assertRaisesRegex(ValueError, "témoin incompatible"):
                    RUN_EVALS.execute(args)
                version.return_value = "codex test"
                codex.reset_mock()
                self.assertEqual(RUN_EVALS.execute(args), 0)
                self.assertEqual(codex.call_count, 2)  # traitement et jugement uniquement

    def test_resume_rejects_old_traces_without_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            runs = Path(temp_dir)
            (runs / "old.jsonl").write_text("ancienne trace", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "manifeste de campagne"):
                RUN_EVALS.prepare_campaign(runs, {"manifest_version": 1}, resume=True)

    def test_reused_baseline_requires_identical_case_bank(self) -> None:
        cases = RUN_EVALS.read_json(ROOT / "eval" / "cases.json")["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir)
            (source / "evidence.json").write_text(
                json.dumps({"cases": cases[:-1], "responses": {}}),
                encoding="utf-8",
            )
            args = type(
                "Args",
                (),
                {
                    "reuse_baseline_from": source,
                    "campaign_id": "test",
                    "respondent": "model",
                    "judges": [],
                    "resume": False,
                },
            )()
            with self.assertRaisesRegex(ValueError, "banque de cas"):
                RUN_EVALS.execute(args)


if __name__ == "__main__":
    unittest.main()
