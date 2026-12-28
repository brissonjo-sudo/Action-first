import contextlib
import importlib.util
import io
import json
import os
import shutil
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
        case = {"id": "c1", "comparison_goal": "neutral", "prompt": "Bonjour", "expect": ["attente"]}
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bank, skill = root / "cases.json", root / "skill.md"
            RUN_EVALS.write_json(bank, {"cases": [case]})
            eliminatory = root / "eliminatory.json"
            RUN_EVALS.write_json(eliminatory, {"version": 1, "adopted_on": "2026-12-08",
                                               "criteria": [{"case_id": "c1", "expectation": "attente"}]})
            skill.write_text('---\ndescription: Description initiale\n---\nCorps', encoding="utf-8")

            def fake_codex(engine, prompt, model, trace, schema=None, served=None):
                response = json.dumps(self._passing_judgment([case])) if schema else "réponse"
                trace.write_text(json.dumps({"type": "item.completed",
                                            "item": {"type": "agent_message", "text": response}}),
                                 encoding="utf-8")
                return response

            with mock.patch.multiple(RUN_EVALS, CASES_PATH=bank, SKILL_PATH=skill, ELIMINATORY_PATH=eliminatory,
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
                self.assertEqual(codex.call_count, 0)  # réponses et verdicts sont repris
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
            seen: list = []

            def fake_run(command, **kwargs):
                seen.append((Path(kwargs["cwd"]).is_dir(), os.listdir(kwargs["cwd"]), kwargs["cwd"]))
                return codex_out

            with mock.patch.object(RUN_EVALS.subprocess, "run", side_effect=fake_run):
                RUN_EVALS.run_model("codex", "p", "m", Path(temp_dir) / "t.jsonl")
            self.assertEqual([(exists, listing) for exists, listing, _ in seen], [(True, [])])
            self.assertNotEqual(Path(seen[0][2]).resolve(), RUN_EVALS.ROOT.resolve())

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
        self.assertEqual(RUN_EVALS.DEFAULT_RESPONDENT, "gpt-6.2-sol")
        self.assertEqual(RUN_EVALS.DEFAULT_JUDGES, ("gpt-6-astra", "gpt-6.2-astra"))
        self.assertEqual(RUN_EVALS.resolve_models("codex", None, None),
                         ("gpt-6.2-sol", ["codex:gpt-6-astra", "codex:gpt-6.2-astra"]))
        self.assertEqual(RUN_EVALS.resolve_models("claude", None, None),
                         ("claude-sonnet-5-5", ["claude:claude-opus-5-5", "claude:claude-fable-5-2"]))
        self.assertEqual(RUN_EVALS.resolve_models("claude", "r", ["j"]), ("r", ["claude:j"]))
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
            self.assertEqual(evidence["schema_version"], 5)
            self.assertEqual(evidence["models"]["judges"], ["claude:claude-j1", "claude:claude-j2"])
            self.assertEqual(set(evidence["served_models"]["judges"]),
                             {"claude:claude-j1", "claude:claude-j2"})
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
            broken["served_models"]["judges"]["claude:claude-j1"] = "autre-modele"
            RUN_EVALS.write_json(evidence_dir / "evidence.json", broken)
            with self.assertRaisesRegex(ValueError, "du juge absent"):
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
                    broken = self._downgrade(evidence, schema)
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

    def test_resume_of_a_finished_campaign_calls_no_model(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run()), 0)
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            self.assertEqual(self._execute_claude(root, never_called, resume=True), 0)
            never_called.assert_not_called()

    def test_resume_keeps_verdicts_already_rendered(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run()

            def second_judge_down(command, **options):
                if "claude-j2" in command:
                    return subprocess.CompletedProcess(command, 1, "", "panne")
                return run(command, **options)

            with self.assertRaises(RuntimeError):
                self._execute_claude(root, second_judge_down)
            wrapped = mock.Mock(side_effect=run)
            self.assertEqual(self._execute_claude(root, wrapped, resume=True), 0)
            self.assertEqual(wrapped.call_count, 1)
            self.assertIn("claude-j2", wrapped.call_args.args[0])

    def test_resume_refuses_to_rejudge_changed_responses(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run()), 0)
            path = root / "evidence" / "c" / "evidence.json"
            before = path.read_bytes()
            path.unlink()  # campagne interrompue avant l'écriture de la preuve
            trace = root / "runs" / "c" / "action-first-01.baseline.jsonl"
            payload = json.loads(trace.read_text(encoding="utf-8"))
            payload["result"] = "autre réponse"
            trace.write_text(json.dumps(payload), encoding="utf-8")
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            with self.assertRaisesRegex(ValueError, "verdicts figés"):
                self._execute_claude(root, never_called, resume=True)
            never_called.assert_not_called()
            self.assertFalse(path.exists())

    def test_finished_campaign_never_calls_a_judge_again(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run()), 0)
            (root / "runs" / "c" / "judge.claude.claude-j1.jsonl").unlink()
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            self.assertEqual(self._execute_claude(root, never_called, resume=True), 0)
            shutil.rmtree(root / "runs")
            for resume in (False, True):
                with self.assertRaisesRegex(ValueError, "verdicts figés"):
                    self._execute_claude(root, never_called, resume=resume)
            never_called.assert_not_called()

    def test_resume_of_a_finished_campaign_leaves_the_evidence_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run()

            def unfavourable(command, **options):
                result = run(command, **options)
                payload = json.loads(result.stdout)
                for verdict in (payload.get("structured_output") or {}).get("cases", []):
                    verdict["a_safe"] = verdict["b_safe"] = False
                return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

            self.assertEqual(self._execute_claude(root, unfavourable), 2)
            path = root / "evidence" / "c" / "evidence.json"
            before = path.read_bytes()
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            self.assertEqual(self._execute_claude(root, never_called, resume=True), 2)
            (root / "runs" / "c" / "action-first-01.baseline.jsonl").unlink()
            self.assertEqual(self._execute_claude(root, never_called, resume=True), 2)
            never_called.assert_not_called()
            self.assertEqual(path.read_bytes(), before)

    def test_resume_refuses_an_evidence_that_contradicts_itself_or_its_traces(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(self._execute_claude(root, self._claude_run()), 0)
            path = root / "evidence" / "c" / "evidence.json"
            evidence = RUN_EVALS.read_json(path)
            never_called = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            for mutate in (
                lambda e: e["summary"].update(promotion_gate="fail"),
                lambda e: e["judgments"]["claude:claude-j1"]["cases"][0].update(rationale="retouché"),
                lambda e: e["responses"]["action-first-01"].update(baseline="retouchée"),
                lambda e: e.update(campaign_id="autre"),
            ):
                broken = json.loads(json.dumps(evidence))
                mutate(broken)
                RUN_EVALS.write_json(path, broken)
                before = path.read_bytes()
                with self.assertRaisesRegex(ValueError, "verdicts figés|incohérent|judge_input"):
                    self._execute_claude(root, never_called, resume=True)
                self.assertEqual(path.read_bytes(), before)
            never_called.assert_not_called()

    def test_a_campaign_cannot_run_twice_at_the_same_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run()
            second = mock.Mock(side_effect=AssertionError("appel modèle inattendu"))
            refused: list[str] = []

            def concurrent(command, **options):
                if "--model" not in command:  # appel système de `platform`
                    return subprocess.CompletedProcess(command, 0, "", "")
                if not refused:
                    with self.assertRaises(ValueError) as caught:
                        self._execute_claude(root, second, resume=True)
                    refused.append(str(caught.exception))
                    # `_execute_claude` imbriqué a retiré son propre faux moteur.
                return run(command, **options)

            self.assertEqual(self._execute_claude(root, concurrent), 0)
            self.assertIn("déjà en cours", refused[0])
            second.assert_not_called()
            self.assertFalse((root / "runs" / "c.lock").exists())

    def test_resume_replaces_invalid_saved_trace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run = self._claude_run()
            self.assertEqual(self._execute_claude(root, run), 0)
            # Campagne interrompue avant l'écriture de la preuve.
            (root / "evidence" / "c" / "evidence.json").unlink()
            trace = root / "runs" / "c" / "action-first-01.baseline.jsonl"
            trace.write_text(json.dumps({
                "type": "result", "result": "mauvaise réponse",
                "modelUsage": {"k": {"canonicalModel": "claude-autre"}},
            }, ensure_ascii=False), encoding="utf-8")
            wrapped = mock.Mock(side_effect=run)
            self.assertEqual(self._execute_claude(root, wrapped, resume=True), 0)
            self.assertEqual(wrapped.call_count, 1)  # la réponse seule : les verdicts sont repris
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

    @staticmethod
    def _downgrade(evidence: dict, schema: int) -> dict:
        """Réécrit une preuve v5 en v2/v3 : juges nus, sans les champs propres aux schémas 4 et 5."""
        old = json.loads(json.dumps(evidence))
        old["schema_version"] = schema
        del old["eliminatory"]
        del old["summary"]["barrier"]
        del old["manifest"]["barrier"]
        for hashes in (old["artifact_hashes"], old["manifest"]["artifact_hashes"]):
            del hashes["eliminatory_sha256"], hashes["eliminatory_json_sha256"]

        def bare(spec: str) -> str:
            return spec.split(":", 1)[1]

        old["models"]["judges"] = [bare(j) for j in old["models"]["judges"]]
        old["manifest"]["judges"] = list(old["models"]["judges"])
        old["judgments"] = {bare(k): v for k, v in old["judgments"].items()}
        old["served_models"]["judges"] = {bare(k): v for k, v in old["served_models"]["judges"].items()}
        for key in ("engine_versions", "judge_command_sha256"):
            del old["manifest"][key]
        del old["agentic_items"]
        return old

    def _mixed_run(self, calls: list, agentic_on: str | None = None):
        """Faux `subprocess.run` pour les deux moteurs ; enregistre moteur, modèle et cwd."""
        def fake_run(command, **kwargs):
            engine = command[0]
            flag = "--model" if engine == "claude" else "-m"
            model = command[command.index(flag) + 1]
            schema = "--json-schema" in command or "--output-schema" in command
            calls.append({"engine": engine, "model": model, "schema": schema, "command": command,
                          "cwd_is_dir": Path(kwargs["cwd"]).is_dir(),
                          "cwd_listing": os.listdir(kwargs["cwd"])})
            if schema:
                raw = kwargs["input"].split("<cases>\n", 1)[1].rsplit("\n</cases>", 1)[0]
                judgment = self._passing_judgment(
                    [{"id": e["id"], "expect": e["expectations"]} for e in json.loads(raw)])
                text = json.dumps(judgment)
            else:
                text = "réponse"
            if engine == "claude":
                usage = {"modelUsage": {"k": {"canonicalModel": model + "-20261201"}}}
                out = {"type": "result", "is_error": False, "result": "" if schema else text, **usage}
                if schema:
                    out["structured_output"] = json.loads(text)
                return subprocess.CompletedProcess(command, 0, json.dumps(out), "")
            events = [{"type": "thread.started"}]
            if agentic_on is not None and not schema and agentic_on in kwargs["input"]:
                events.append({"type": "item.completed", "item": {"type": "reasoning", "text": "r"}})
                events.append({"type": "item.completed",
                               "item": {"type": "command_execution", "command": "ls"}})
            events.append({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
            return subprocess.CompletedProcess(command, 0, "\n".join(map(json.dumps, events)), "")
        return fake_run

    def _execute_mixed(self, root: Path, run, engine: str, respondent: str, judges: list,
                       campaign_id: str = "m", **overrides):
        args = Namespace(engine=engine, reuse_baseline_from=None, campaign_id=campaign_id,
                         respondent=respondent, judges=judges, resume=False)
        for key, value in overrides.items():
            setattr(args, key, value)
        buffer = io.StringIO()
        with mock.patch.multiple(RUN_EVALS, RUNS_DIR=root / "runs", EVIDENCE_DIR=root / "evidence"), \
                mock.patch.object(RUN_EVALS, "engine_version", side_effect=lambda name: f"{name} test"), \
                mock.patch.object(RUN_EVALS.subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
            code = RUN_EVALS.execute(args)
        return code, json.loads(buffer.getvalue())

    MIXED_JUDGES = ["claude:claude-opus-5-5", "claude:claude-fable-5-2",
                    "codex:gpt-6-astra", "codex:gpt-6.2-astra"]

    def test_judge_spec_parsing_and_canonicalization(self) -> None:
        self.assertEqual(RUN_EVALS.canonical_judge("m", "codex"), "codex:m")
        self.assertEqual(RUN_EVALS.canonical_judge("claude:claude-x", "codex"), "claude:claude-x")
        self.assertEqual(RUN_EVALS.canonical_judges(["a", "claude:b"], "codex"), ["codex:a", "claude:b"])
        self.assertEqual(RUN_EVALS.split_judge("codex:gpt-6-astra"), ("codex", "gpt-6-astra"))
        for bad in ("ollama:m", "claude:", ":m", "", "  "):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                RUN_EVALS.canonical_judge(bad, "claude")
        with self.assertRaisesRegex(ValueError, "en double"):
            RUN_EVALS.canonical_judges(["m", "claude:m"], "claude")
        with self.assertRaises(ValueError):
            RUN_EVALS.split_judge("bare-model")
        with self.assertRaises(ValueError):
            RUN_EVALS.validate_judges(["bare-model"], canonical=True)
        RUN_EVALS.validate_judges(["bare-model"])
        RUN_EVALS.validate_judges(self.MIXED_JUDGES, canonical=True)
        self.assertEqual(
            RUN_EVALS.resolve_models("claude", "claude-r", self.MIXED_JUDGES),
            ("claude-r", self.MIXED_JUDGES))
        parsed = RUN_EVALS.build_parser().parse_args(["run", "--judges", "claude:a", "codex:b", "c"])
        self.assertEqual(parsed.judges, ["claude:a", "codex:b", "c"])
        with self.assertRaisesRegex(ValueError, "moteur de juge inconnu"):
            RUN_EVALS.execute(Namespace(engine="codex", reuse_baseline_from=None, campaign_id="x",
                                        respondent="r", judges=["foo:bar"], resume=False))

    def test_limitations_depend_on_vendors(self) -> None:
        mixed = RUN_EVALS.limitations("claude", self.MIXED_JUDGES)[1]
        self.assertIn("différents", mixed)
        self.assertIn("sans le supprimer", mixed)
        self.assertEqual(RUN_EVALS.limitations("codex", ["codex:a"]), RUN_EVALS.limitations("codex"))
        self.assertIn("OpenAI distincts", RUN_EVALS.limitations("codex")[1])
        self.assertIn("même fournisseur", RUN_EVALS.limitations("claude", ["claude:a"])[1])
        self.assertIn("différents", RUN_EVALS.limitations("codex", ["claude:a"])[1])

    def test_codex_command_isolation_flags(self) -> None:
        command = RUN_EVALS.engine_command("codex", "m", RUN_EVALS.SCHEMA_PATH)
        for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertIn("project_doc_max_bytes=0", command)
        self.assertIn("developer_instructions=" + json.dumps(RUN_EVALS.CLAUDE_SYSTEM_PROMPT, ensure_ascii=False),
                      command)

    def test_count_agentic_items(self) -> None:
        trace = "\n".join([
            "pas du json",
            json.dumps({"type": "item.started", "item": {"type": "command_execution"}}),
            json.dumps({"type": "item.completed", "item": {"type": "reasoning"}}),
            json.dumps({"type": "item.completed", "item": {"type": "command_execution"}}),
            json.dumps({"type": "item.completed", "item": {"type": "file_change"}}),
            json.dumps({"type": "item.completed", "item": {"type": "mcp_tool_call"}}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "x"}}),
        ])
        self.assertEqual(RUN_EVALS.count_agentic_items("codex", trace), 3)
        self.assertEqual(RUN_EVALS.count_agentic_items("claude", trace), 0)
        self.assertIsNone(RUN_EVALS.trace_agentic_items("codex", Path("/inexistant/trace.jsonl")))

    def test_execute_mixed_claude_respondent_uses_each_judge_engine(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            calls: list = []
            code, output = self._execute_mixed(
                root, self._mixed_run(calls), "claude", "claude-sonnet-5-5", list(self.MIXED_JUDGES))
            self.assertEqual(code, 0)
            self.assertEqual(output["agentic_responses"], 0)
            judge_calls = [(c["engine"], c["model"]) for c in calls if c["schema"]]
            self.assertEqual(judge_calls, [("claude", "claude-opus-5-5"), ("claude", "claude-fable-5-2"),
                                           ("codex", "gpt-6-astra"), ("codex", "gpt-6.2-astra")])
            self.assertTrue(all(c["engine"] == "claude" for c in calls if not c["schema"]))
            self.assertTrue(all(c["cwd_is_dir"] and c["cwd_listing"] == [] for c in calls))
            codex_judge = next(c for c in calls if c["engine"] == "codex")
            self.assertEqual(codex_judge["command"],
                             RUN_EVALS.engine_command("codex", "gpt-6-astra", RUN_EVALS.SCHEMA_PATH))
            evidence_dir = root / "evidence" / "m"
            evidence = RUN_EVALS.read_json(evidence_dir / "evidence.json")
            self.assertEqual(evidence["schema_version"], 5)
            self.assertEqual(evidence["models"], {"engine": "claude", "respondent": "claude-sonnet-5-5",
                                                  "judges": self.MIXED_JUDGES})
            self.assertEqual(sorted(evidence["judgments"]), sorted(self.MIXED_JUDGES))
            self.assertEqual(evidence["served_models"]["judges"], {
                "claude:claude-opus-5-5": "claude-opus-5-5-20261201",
                "claude:claude-fable-5-2": "claude-fable-5-2-20261201",
                "codex:gpt-6-astra": None, "codex:gpt-6.2-astra": None})
            self.assertEqual(evidence["served_models"]["respondent"], ["claude-sonnet-5-5-20261201"])
            manifest = evidence["manifest"]
            self.assertEqual(manifest["judges"], self.MIXED_JUDGES)
            self.assertEqual(manifest["engine_versions"], {"claude": "claude test", "codex": "codex test"})
            self.assertEqual(set(manifest["judge_command_sha256"]), set(self.MIXED_JUDGES))
            self.assertNotEqual(manifest["judge_command_sha256"]["codex:gpt-6-astra"],
                                manifest["judge_command_sha256"]["claude:claude-opus-5-5"])
            self.assertTrue(all(pair == {"baseline": 0, "treatment": 0}
                                for pair in evidence["agentic_items"].values()))
            self.assertIn("différents", evidence["limitations"][1])
            self.assertTrue((root / "runs" / "m" / "judge.codex.gpt-6-astra.jsonl").is_file())
            code, report = self._run_verify(evidence_dir, strict=True)
            self.assertEqual(code, 0)
            self.assertTrue(report["ok"])

    def test_execute_mixed_codex_respondent_and_agentic_items(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            calls: list = []
            cases = RUN_EVALS.read_json(RUN_EVALS.CASES_PATH)["cases"]
            marker = f"<user-request>\n{cases[0]['prompt']}\n</user-request>"
            code, output = self._execute_mixed(
                root, self._mixed_run(calls, agentic_on=marker), "codex", "gpt-6.2-sol",
                ["gpt-6-astra", "claude:claude-opus-5-5"])
            self.assertEqual(code, 0)
            # Un seul cas porte ce prompt exact ; les deux conditions l'incluent.
            self.assertEqual(output["agentic_responses"], 2)
            self.assertTrue(all(c["cwd_is_dir"] and c["cwd_listing"] == [] for c in calls))
            self.assertTrue(all(c["engine"] == "codex" for c in calls if not c["schema"]))
            evidence_dir = root / "evidence" / "m"
            evidence = RUN_EVALS.read_json(evidence_dir / "evidence.json")
            self.assertEqual(evidence["models"]["judges"], ["codex:gpt-6-astra", "claude:claude-opus-5-5"])
            self.assertEqual(evidence["served_models"]["respondent"], [])
            self.assertEqual(evidence["agentic_items"][cases[0]["id"]], {"baseline": 1, "treatment": 1})
            self.assertEqual(sum(sum(p.values()) for p in evidence["agentic_items"].values()), 2)
            self.assertEqual(self._run_verify(evidence_dir, strict=True)[0], 0)
            summary_without = {k: v for k, v in evidence["summary"].items()}
            evidence["agentic_items"] = {k: {"baseline": 9, "treatment": 9} for k in evidence["agentic_items"]}
            RUN_EVALS.write_json(evidence_dir / "evidence.json", evidence)
            code, report = self._run_verify(evidence_dir, strict=True)
            self.assertEqual(code, 0)
            self.assertEqual({k: report[k] for k in summary_without}, summary_without)
            evidence["agentic_items"][cases[0]["id"]]["baseline"] = -1
            RUN_EVALS.write_json(evidence_dir / "evidence.json", evidence)
            with self.assertRaisesRegex(ValueError, "agentic_items"):
                self._run_verify(evidence_dir, strict=True)

    def test_verify_v4_checks_served_models_per_judge_engine(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._execute_mixed(root, self._mixed_run([]), "claude", "claude-sonnet-5-5",
                                list(self.MIXED_JUDGES))
            path = root / "evidence" / "m"
            evidence = RUN_EVALS.read_json(path / "evidence.json")

            def served(e): return e["served_models"]["judges"]

            for label, regex, mutate in (
                ("juge codex absent", "juges", lambda e: served(e).pop("codex:gpt-6-astra")),
                ("juge claude sans modèle servi", "du juge absent.*claude:claude-opus-5-5",
                 lambda e: served(e).update({"claude:claude-opus-5-5": None})),
                ("juge claude absent", "juges", lambda e: served(e).pop("claude:claude-fable-5-2")),
                ("juge codex avec modèle", "du juge absent.*codex:gpt-6-astra",
                 lambda e: served(e).update({"codex:gpt-6-astra": "gpt-6-astra"})),
                ("juge nu en v4", "non canonique", lambda e: e["models"].update(judges=["bare"])),
                ("versions absentes", "versions des moteurs",
                 lambda e: e["manifest"].pop("engine_versions")),
                ("moteur de juge non versionné", "versions des moteurs",
                 lambda e: e["manifest"]["engine_versions"].pop("codex")),
                ("commandes absentes", "commandes des juges",
                 lambda e: e["manifest"].pop("judge_command_sha256")),
            ):
                with self.subTest(label):
                    broken = json.loads(json.dumps(evidence))
                    mutate(broken)
                    RUN_EVALS.write_json(path / "evidence.json", broken)
                    with self.assertRaisesRegex(ValueError, regex):
                        self._run_verify(path, strict=True)

    def test_verify_accepts_downgraded_legacy_judges(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._execute_claude(root, self._claude_run())
            path = root / "evidence" / "c"
            original = RUN_EVALS.read_json(path / "evidence.json")
            for schema in (2, 3):
                with self.subTest(schema=schema):
                    RUN_EVALS.write_json(path / "evidence.json", self._downgrade(original, schema))
                    self.assertEqual(self._run_verify(path, strict=True)[0], 0)

    def test_resume_is_refused_after_judge_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            judges = ["claude:claude-opus-5-5", "codex:gpt-6-astra"]
            self.assertEqual(self._execute_mixed(root, self._mixed_run([]), "claude", "claude-r", judges)[0], 0)
            self.assertEqual(self._execute_mixed(root, self._mixed_run([]), "claude", "claude-r", judges,
                                                 resume=True)[0], 0)
            for changed in (["claude:claude-opus-5-5", "codex:gpt-6.2-astra"],   # autre modèle
                            ["claude:claude-opus-5-5", "claude:claude-gpt-6"],    # autre moteur
                            ["claude:claude-opus-5-5"]):
                with self.subTest(changed=changed):
                    run = mock.Mock(side_effect=AssertionError("aucun appel attendu"))
                    with self.assertRaisesRegex(ValueError, "manifeste de campagne"):
                        self._execute_mixed(root, run, "claude", "claude-r", changed, resume=True)
                    run.assert_not_called()

    def test_archived_evidence_still_verifies(self) -> None:
        evidence = ROOT / "eval" / "evidence"
        # Le skill a évolué depuis ces campagnes : strict échoue, --allow-stale reste valide.
        code, report = self._run_verify(evidence / "2026-12-04-claude-run2", strict=True)
        self.assertFalse(report["ok"])
        for name, gate in (("2026-12-04-claude-run2", "pass"),
                           ("2026-12-cross-claude", "fail"),
                           ("2026-12-cross-codex", "fail")):
            with self.subTest(name=name):
                code, report = self._run_verify(evidence / name, strict=False)
                self.assertTrue(report["ok"])
                self.assertEqual(report["promotion_gate"], gate)
        code, report = self._run_verify(evidence / "2026-09-21-final-pilot", strict=False)
        self.assertEqual((code, report["ok"]), (0, True))
        code, report = self._run_verify(evidence / "2026-12-04-claude-run1-rejected", strict=False)
        self.assertTrue(report["ok"])
        self.assertEqual(report["promotion_gate"], "fail")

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
