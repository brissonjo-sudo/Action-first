import contextlib
import importlib.util
import io
import json
import os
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
        cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(path, RUN_EVALS.sha256_file(RUN_EVALS.SKILL_PATH),
                                 RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH), cases)
            evidence = RUN_EVALS.read_json(path / "evidence.json")
            evidence["summary"]["promotion_gate"] = "fail"
            RUN_EVALS.write_json(path / "evidence.json", evidence)
            code, output = self._run_verify(path)
            self.assertEqual(code, 1)
            self.assertEqual(output["error"], "résumé incohérent")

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

    def _write_evidence(self, path: Path, skill_sha: str, cases_sha: str, cases: list,
                        extra_hashes: dict | None = None) -> None:
        mappings = {case["id"]: {"baseline": "A", "treatment": "B"} for case in cases}
        judgments = {"judge": self._passing_judgment(cases)}
        (path / "evidence.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "artifact_hashes": {"skill_sha256": skill_sha, "cases_sha256": cases_sha,
                                        **(extra_hashes or {})},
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

            def fake_codex(engine, prompt, model, trace, schema=None, served=None):
                response = json.dumps(self._passing_judgment([case])) if schema else "réponse"
                trace.write_text(json.dumps({"type": "item.completed",
                                            "item": {"type": "agent_message", "text": response}}),
                                 encoding="utf-8")
                return response

            with mock.patch.multiple(RUN_EVALS, CASES_PATH=bank, SKILL_PATH=skill,
                                     RUNS_DIR=root / "runs", EVIDENCE_DIR=root / "evidence"), \
                    mock.patch.object(RUN_EVALS, "engine_version", return_value="codex test") as version, \
                    mock.patch.object(RUN_EVALS, "run_model", side_effect=fake_codex) as codex, \
                    contextlib.redirect_stdout(io.StringIO()):
                args = Namespace(engine="codex", reuse_baseline_from=None, campaign_id="first",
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
                args.engine = "claude"
                with self.assertRaisesRegex(ValueError, "témoin incompatible"):
                    RUN_EVALS.execute(args)
                args.engine = "codex"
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
                    "engine": "codex",
                    "reuse_baseline_from": source,
                    "campaign_id": "test",
                    "respondent": "model",
                    "judges": [],
                    "resume": False,
                },
            )()
            with self.assertRaisesRegex(ValueError, "banque de cas"):
                RUN_EVALS.execute(args)

    def test_claude_command_shape(self) -> None:
        command = RUN_EVALS.engine_command("claude", "m")
        self.assertEqual(command[:4], ["claude", "-p", "--model", "m"])
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertEqual(command[command.index("--setting-sources") + 1], "")
        for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
            self.assertIn(flag, command)
        self.assertNotIn("--json-schema", command)
        self.assertEqual(command[command.index("--system-prompt") + 1], RUN_EVALS.CLAUDE_SYSTEM_PROMPT)
        self.assertEqual(command[-2:], ["--output-format", "json"])  # pas de prompt positionnel
        with_schema = RUN_EVALS.engine_command("claude", "m", RUN_EVALS.SCHEMA_PATH)
        schema = {k: v for k, v in RUN_EVALS.read_json(RUN_EVALS.SCHEMA_PATH).items() if k != "$schema"}
        compact = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(with_schema[with_schema.index("--json-schema") + 1], compact)
        self.assertEqual(with_schema[-2:], ["--json-schema", compact])
        self.assertEqual(RUN_EVALS.engine_command("codex", "m"), RUN_EVALS.codex_command("m"))

    def test_extract_claude_result(self) -> None:
        usage = {"modelUsage": {"alias": {"canonicalModel": "claude-x-1"}}}
        text = json.dumps({"type": "result", "is_error": False, "result": "réponse", **usage})
        self.assertEqual(RUN_EVALS.extract_claude_result(text, False), ("réponse", "claude-x-1"))
        structured = json.dumps({"type": "result", "structured_output": {"cases": []}, "result": ""})
        self.assertEqual(RUN_EVALS.extract_claude_result(structured, True), ('{"cases": []}', None))
        with self.assertRaises(ValueError):
            RUN_EVALS.extract_claude_result(json.dumps({"type": "result", "result": "x"}), True)
        with self.assertRaises(ValueError):
            RUN_EVALS.extract_claude_result(json.dumps({"type": "result", "is_error": True, "result": "x"}), False)
        with self.assertRaises(ValueError):
            RUN_EVALS.extract_claude_result(json.dumps({"type": "other", "result": "x"}), False)

    def test_extract_claude_result_rejects_ambiguous_usage(self) -> None:
        text = json.dumps({
            "type": "result", "result": "réponse", "modelUsage": {
                "first": {"canonicalModel": "claude-x"},
                "second": {"canonicalModel": "claude-y"},
            },
        })
        with self.assertRaisesRegex(ValueError, "modèles servis Claude ambigus"):
            RUN_EVALS.extract_claude_result(text, False)

    def test_run_model_claude_uses_empty_cwd_and_records_served_model(self) -> None:
        out = json.dumps({"type": "result", "result": "ok", "modelUsage": {"k": {"canonicalModel": "claude-served"}}})
        completed = subprocess.CompletedProcess([], 0, out, "")
        with tempfile.TemporaryDirectory() as temp_dir:
            trace = Path(temp_dir) / "t.jsonl"
            served: list[str] = []
            with mock.patch.object(RUN_EVALS.subprocess, "run", return_value=completed) as mocked:
                self.assertEqual(RUN_EVALS.run_model("claude", "prompt", "claude-served", trace, served=served), "ok")
            cwd = Path(mocked.call_args.kwargs["cwd"]).resolve()
            self.assertNotIn(RUN_EVALS.ROOT.resolve(), [cwd, *cwd.parents])
            self.assertEqual(mocked.call_args.kwargs["input"], "prompt")
            self.assertEqual(served, ["claude-served"])
            self.assertTrue(trace.exists())
        codex_out = subprocess.CompletedProcess(
            [], 0, '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n', "")
        with tempfile.TemporaryDirectory() as temp_dir:
            with mock.patch.object(RUN_EVALS.subprocess, "run", return_value=codex_out) as mocked:
                RUN_EVALS.run_model("codex", "p", "m", Path(temp_dir) / "t.jsonl")
            self.assertEqual(mocked.call_args.kwargs["cwd"], RUN_EVALS.ROOT)

    def test_failures_write_failed_file_and_no_trace(self) -> None:
        cases = {
            "exit": subprocess.CompletedProcess([], 1, "sortie", "erreur"),
            "extraction": subprocess.CompletedProcess([], 0, json.dumps({"type": "result", "is_error": True}), ""),
        }
        for name, completed in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as temp_dir:
                trace = Path(temp_dir) / "t.jsonl"
                with mock.patch.object(RUN_EVALS.subprocess, "run", return_value=completed):
                    with self.assertRaises(RuntimeError):
                        RUN_EVALS.run_model("claude", "p", "m", trace)
                self.assertFalse(trace.exists())
                self.assertFalse(trace.with_suffix(".pending").exists())
                self.assertIn(completed.stdout, trace.with_suffix(".failed").read_text(encoding="utf-8"))

    def test_engine_defaults_resolution(self) -> None:
        self.assertEqual(RUN_EVALS.resolve_models("codex", None, None),
                         (RUN_EVALS.DEFAULT_RESPONDENT, list(RUN_EVALS.DEFAULT_JUDGES)))
        self.assertEqual(RUN_EVALS.resolve_models("claude", None, None),
                         ("claude-sonnet-5-5", ["claude-opus-5-5", "claude-fable-5-2"]))
        self.assertEqual(RUN_EVALS.resolve_models("claude", "r", ["j"]), ("r", ["j"]))
        parsed = RUN_EVALS.build_parser().parse_args(["run", "--engine", "claude"])
        self.assertEqual((parsed.engine, parsed.respondent, parsed.judges), ("claude", None, None))
        self.assertEqual(RUN_EVALS.build_parser().parse_args(["run"]).engine, "codex")

    def test_verify_rejects_tampered_cases_even_when_allowing_stale(self) -> None:
        cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            self._write_evidence(path, RUN_EVALS.sha256_file(RUN_EVALS.SKILL_PATH),
                                 RUN_EVALS.sha256_file(RUN_EVALS.CASES_PATH), cases[:-1],
                                 {"cases_json_sha256": RUN_EVALS.json_digest(cases)})
            code, output = self._run_verify(path, strict=False)
        self.assertEqual(code, 1)
        self.assertFalse(output["ok"])
        self.assertIn("cases_json_sha256", output["error"])

    def test_verify_v1_evidence_reports_cases_integrity_not_checkable(self) -> None:
        code, output = self._run_verify(ROOT / "eval" / "evidence" / "2026-09-21-final-pilot", strict=False)
        self.assertNotEqual(code, 1)
        self.assertEqual(output["cases_integrity"], "non contrôlable (preuve v1)")

    def _claude_run(self, served_for=lambda model: model, cwd_seen=None):
        def fake_run(command, **kwargs):
            model = command[command.index("--model") + 1]
            if cwd_seen is not None:
                cwd_seen.append((kwargs["cwd"], Path(kwargs["cwd"]).is_dir(), os.listdir(kwargs["cwd"])))
            usage = {"modelUsage": {"k": {"canonicalModel": served_for(model)}}}
            prompt = kwargs["input"]
            if "--json-schema" in command:
                raw = prompt.split("<cases>\n", 1)[1].rsplit("\n</cases>", 1)[0]
                entries = json.loads(raw)
                judgment = self._passing_judgment([{"id": e["id"], "expect": e["expectations"]} for e in entries])
                out = {"type": "result", "is_error": False, "result": "", "structured_output": judgment, **usage}
            else:
                out = {"type": "result", "is_error": False, "result": "réponse", **usage}
            return subprocess.CompletedProcess(command, 0, json.dumps(out), "")
        return fake_run

    def _execute_claude(self, root: Path, run, campaign_id="c", **overrides):
        args = Namespace(engine="claude", reuse_baseline_from=None, campaign_id=campaign_id,
                         respondent="claude-resp", judges=["claude-j1", "claude-j2"], resume=False)
        for key, value in overrides.items():
            setattr(args, key, value)
        with mock.patch.multiple(RUN_EVALS, RUNS_DIR=root / "runs", EVIDENCE_DIR=root / "evidence"), \
                mock.patch.object(RUN_EVALS, "engine_version", return_value="claude test"), \
                mock.patch.object(RUN_EVALS.subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()):
            return RUN_EVALS.execute(args)

    def test_execute_claude_end_to_end_records_served_models_and_verifies(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            seen: list = []
            run = self._claude_run(lambda model: model + "-20261201", seen)
            self.assertEqual(self._execute_claude(root, run), 0)
            self.assertTrue(seen)
            for cwd, exists, listing in seen:
                self.assertTrue(exists)
                self.assertEqual(listing, [])
            evidence_dir = root / "evidence" / "c"
            evidence = RUN_EVALS.read_json(evidence_dir / "evidence.json")
            self.assertEqual(evidence["served_models"]["respondent"], ["claude-resp-20261201"])
            self.assertEqual(set(evidence["served_models"]["judges"]), {"claude-j1", "claude-j2"})
            code, _ = self._run_verify(evidence_dir, strict=True)
            self.assertEqual(code, 0)

            broken = json.loads(json.dumps(evidence))
            del broken["served_models"]
            RUN_EVALS.write_json(evidence_dir / "evidence.json", broken)
            with self.assertRaisesRegex(ValueError, "served_models"):
                self._run_verify(evidence_dir, strict=True)

            broken = json.loads(json.dumps(evidence))
            broken["models"]["engine"] = "codex"
            broken["served_models"] = None
            RUN_EVALS.write_json(evidence_dir / "evidence.json", broken)
            with self.assertRaisesRegex(ValueError, "moteur du manifeste"):
                self._run_verify(evidence_dir, strict=True)

            broken = json.loads(json.dumps(evidence))
            del broken["models"]["engine"]
            RUN_EVALS.write_json(evidence_dir / "evidence.json", broken)
            with self.assertRaisesRegex(ValueError, "moteur absent"):
                self._run_verify(evidence_dir, strict=True)

            broken = json.loads(json.dumps(evidence))
            broken["served_models"]["judges"]["claude-j1"] = "autre-modele"
            RUN_EVALS.write_json(evidence_dir / "evidence.json", broken)
            with self.assertRaisesRegex(ValueError, "juges"):
                self._run_verify(evidence_dir, strict=True)

    def test_execute_claude_rejects_served_model_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run(lambda model: "claude-autre")
            with self.assertRaisesRegex(RuntimeError, "modèle servi différent"):
                self._execute_claude(root, run)
            self.assertFalse((root / "evidence" / "c" / "evidence.json").exists())
            trace = root / "runs" / "c" / "action-first-01.baseline.jsonl"
            self.assertFalse(trace.exists())
            self.assertIn("claude-autre", trace.with_suffix(".failed").read_text(encoding="utf-8"))
            self.assertEqual(self._execute_claude(root, self._claude_run(), resume=True), 0)
            self.assertTrue(trace.exists())

    def test_reused_baselines_require_complete_served_models(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run(), campaign_id="first"), 0)
            source = root / "evidence" / "first"
            self.assertEqual(self._execute_claude(root, self._claude_run(), campaign_id="second",
                                                  reuse_baseline_from=source), 0)
            second = RUN_EVALS.read_json(root / "evidence" / "second" / "evidence.json")
            self.assertEqual(second["served_models"]["respondent"], ["claude-resp"])
            self.assertNotIn("respondent_partial", second["served_models"])
            evidence = RUN_EVALS.read_json(source / "evidence.json")
            evidence["served_models"].pop("respondent")
            RUN_EVALS.write_json(source / "evidence.json", evidence)
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            with self.assertRaisesRegex(ValueError, "répondant absent"):
                self._execute_claude(root, never_called, campaign_id="third",
                                     reuse_baseline_from=source)
            never_called.assert_not_called()

    def test_verify_rejects_partial_and_missing_or_modified_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run()), 0)
            path = root / "evidence" / "c"
            evidence = RUN_EVALS.read_json(path / "evidence.json")
            for label, mutate in (
                ("schéma de preuve", lambda e: e.update(schema_version=9)),
                ("schéma de preuve", lambda e: e.pop("schema_version")),
                ("schéma 1", lambda e: e.update(schema_version=1)),
                ("provenance", lambda e: e["served_models"].update(respondent_partial=True)),
                ("réponses enregistrées", lambda e: e.pop("responses")),
                ("judge_input_sha256", lambda e: e.pop("judge_input_sha256")),
                ("judge_input_sha256", lambda e: e["responses"]["action-first-01"].update(
                    baseline="autre réponse")),
            ):
                with self.subTest(label=label):
                    broken = json.loads(json.dumps(evidence))
                    mutate(broken)
                    RUN_EVALS.write_json(path / "evidence.json", broken)
                    with self.assertRaisesRegex(ValueError, label):
                        self._run_verify(path, strict=True)
            for schema in (2, 3):
                with self.subTest(schema=schema):
                    broken = json.loads(json.dumps(evidence))
                    broken["schema_version"] = schema
                    del broken["artifact_hashes"]["cases_json_sha256"]
                    del broken["manifest"]["artifact_hashes"]["cases_json_sha256"]
                    RUN_EVALS.write_json(path / "evidence.json", broken)
                    code, output = self._run_verify(path, strict=True)
                    self.assertEqual(code, 1)
                    self.assertIn("cases_json_sha256", output["error"])
                    if schema == 3:
                        self.assertEqual(self._run_verify(path, strict=False)[0], 1)
                    else:
                        code, output = self._run_verify(path, strict=False)
                        self.assertEqual(code, 0)
                        self.assertIn("non contrôlable", output["cases_integrity"])

    def test_resume_replaces_invalid_saved_trace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run()
            self.assertEqual(self._execute_claude(root, run), 0)
            trace = root / "runs" / "c" / "action-first-01.baseline.jsonl"
            trace.write_text(json.dumps({
                "type": "result", "result": "mauvaise réponse",
                "modelUsage": {"k": {"canonicalModel": "claude-autre"}},
            }, ensure_ascii=False), encoding="utf-8")
            wrapped = mock.Mock(side_effect=run)
            self.assertEqual(self._execute_claude(root, wrapped, resume=True), 0)
            self.assertEqual(wrapped.call_count, 3)  # une réponse puis les deux juges
            self.assertIn("mauvaise réponse", trace.with_suffix(".failed").read_text(
                encoding="utf-8"))
            self.assertNotIn("mauvaise réponse", trace.read_text(encoding="utf-8"))

    def test_timeouts_write_failed_file_and_no_trace(self) -> None:
        for stdout in (b"partiel", "partiel", None):
            with self.subTest(stdout=stdout), tempfile.TemporaryDirectory() as temp_dir:
                trace = Path(temp_dir) / "t.jsonl"
                error = subprocess.TimeoutExpired(["claude"], 1, output=stdout, stderr=b"err")
                with mock.patch.object(RUN_EVALS.subprocess, "run", side_effect=error) as mocked:
                    with self.assertRaisesRegex(RuntimeError, "délai dépassé"):
                        RUN_EVALS.run_model("claude", "p", "m", trace)
                    self.assertEqual(mocked.call_args.kwargs["timeout"], RUN_EVALS.RESPONSE_TIMEOUT_S)
                    with self.assertRaisesRegex(RuntimeError, "délai dépassé"):
                        RUN_EVALS.run_model("claude", "p", "m", trace, RUN_EVALS.SCHEMA_PATH)
                    self.assertEqual(mocked.call_args.kwargs["timeout"], RUN_EVALS.JUDGE_TIMEOUT_S)
                self.assertFalse(trace.exists())
                self.assertIn("--- stderr ---", trace.with_suffix(".failed").read_text(encoding="utf-8"))
        with mock.patch.object(RUN_EVALS.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["claude"], 60)):
            with self.assertRaisesRegex(RuntimeError, "délai dépassé"):
                RUN_EVALS.engine_version("claude")

    def test_served_matches(self) -> None:
        self.assertTrue(RUN_EVALS.served_matches("claude-x", "claude-x"))
        self.assertTrue(RUN_EVALS.served_matches("claude-x", "claude-x-20261201"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", "claude-x-20261301"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", "claude-x-2026"))
        self.assertFalse(RUN_EVALS.served_matches("sonnet", "claude-sonnet-5-5"))
        self.assertFalse(RUN_EVALS.served_matches("sonnet", "sonnet"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", "claude-x-2-20261201"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", "20261201"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x-20261201", "claude-x-20261201-20261202"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", "claude-y"))
        self.assertFalse(RUN_EVALS.served_matches("claude-x", None))


class ClaudeSchemaArgumentTests(unittest.TestCase):
    def test_claude_schema_argument_omits_draft_meta_reference(self) -> None:
        command = RUN_EVALS.claude_command("model", RUN_EVALS.SCHEMA_PATH)
        payload = json.loads(command[command.index("--json-schema") + 1])
        self.assertNotIn("$schema", payload)
        self.assertEqual(payload["required"], ["cases"])


if __name__ == "__main__":
    unittest.main()
