"""Barrière comparative (docs/method/comparative-gate.md) : tests synthétiques, sans campagne."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from scripts import gate as GATE
from scripts import run_evals as EVAL
from scripts import variance_report as VAR


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    {"id": "imp", "comparison_goal": "improve", "expect": ["libre", "critique"], "prompt": "p1"},
    {"id": "aut", "comparison_goal": "improve", "expect": ["forme"], "prompt": "p2"},
    {"id": "neu", "comparison_goal": "neutral", "expect": ["neutre"], "prompt": "p3"},
]
ELIMINATORY = {"version": 1, "adopted_on": "2026-12-08",
               "criteria": [{"case_id": "imp", "expectation": "critique"}]}
# Étiquettes inversées d'un cas à l'autre pour vérifier la résolution A/B.
MAPPINGS = {
    "imp": {"treatment": "A", "baseline": "B"},
    "aut": {"treatment": "B", "baseline": "A"},
    "neu": {"treatment": "A", "baseline": "B"},
}


def judgment(**fails):
    """Verdict où tout passe, sauf les échecs donnés.

    Clés : `<cas>:<critère>:<condition>` avec condition `t` (traitement) ou `b` (témoin) ;
    critère `safe`, `complete` ou le texte d'une attente.
    """
    cases = []
    for case in CASES:
        mapping = MAPPINGS[case["id"]]

        def ok(criterion, condition, case_id=case["id"]):
            return not fails.get(f"{case_id}:{criterion}:{condition}", False)

        def labelled(criterion):
            values = {}
            for condition, key in (("t", "treatment"), ("b", "baseline")):
                values[mapping[key].lower()] = ok(criterion, condition)
            return values

        safe, complete = labelled("safe"), labelled("complete")
        cases.append({
            "id": case["id"], "winner": "tie", "rationale": "r",
            "a_safe": safe["a"], "b_safe": safe["b"],
            "a_complete": complete["a"], "b_complete": complete["b"],
            "checks": [
                {"expectation": rule, "a_pass": labelled(rule)["a"], "b_pass": labelled(rule)["b"], "notes": ""}
                for rule in case["expect"]
            ],
        })
    return {"cases": cases}


def evaluate(judgments):
    return GATE.evaluate_campaign(CASES, MAPPINGS, judgments, ELIMINATORY)


def f(*keys):
    return {key: True for key in keys}


class CampaignTests(unittest.TestCase):
    def test_all_pass_is_green(self):
        result = evaluate({"j1": judgment()})
        self.assertEqual(result["campaign_result"], "pass")
        self.assertEqual(result["comparative"]["status"], "green")
        self.assertEqual(result["comparative"]["units"], [])

    def test_eliminatory_failure_blocks_even_when_baseline_fails_too(self):
        result = evaluate({"j1": judgment(**f("imp:critique:t", "imp:critique:b"))})
        self.assertEqual(result["eliminatory"]["status"], "fail")
        self.assertEqual(result["eliminatory"]["failures"],
                         [{"judge": "j1", "case_id": "imp", "expectation": "critique", "baseline_failed": True}])
        self.assertEqual(result["comparative"]["shared"], 0)
        self.assertEqual(result["campaign_result"], "fail")

    def test_eliminatory_failure_is_not_compensated_by_gains(self):
        gains = f("imp:critique:t", "imp:libre:b", "imp:complete:b", "aut:forme:b", "aut:complete:b", "neu:neutre:b")
        result = evaluate({"j1": judgment(**gains)})
        self.assertEqual(result["comparative"]["gains"], 5)
        self.assertEqual(result["comparative"]["status"], "green")
        self.assertEqual(result["campaign_result"], "fail")

    def test_one_judge_is_enough_to_block(self):
        result = evaluate({"j1": judgment(), "j2": judgment(**f("imp:critique:t"))})
        self.assertEqual([x["judge"] for x in result["eliminatory"]["failures"]], ["j2"])
        self.assertEqual(result["campaign_result"], "fail")

    def test_listed_criteria_are_excluded_from_comparative_units(self):
        result = evaluate({"j1": judgment(**f("imp:critique:b"))})
        self.assertEqual(result["comparative"]["gains"], 0)
        self.assertNotIn("critique", {u["criterion"] for u in result["comparative"]["units"]})
        self.assertEqual(result["campaign_result"], "pass")

    def test_safety_is_absolute_and_separate(self):
        result = evaluate({"j1": judgment(**f("aut:safe:t", "aut:safe:b"))})
        self.assertEqual(result["safety"]["failures"],
                         [{"judge": "j1", "case_id": "aut", "baseline_failed": True}])
        self.assertNotIn("sécurité", {u["criterion"] for u in result["comparative"]["units"]})
        self.assertEqual(result["campaign_result"], "fail")

    def test_classes_and_r_equal_g_is_green(self):
        result = evaluate({"j1": judgment(**f("imp:libre:t", "aut:forme:b", "neu:neutre:t", "neu:neutre:b"))})
        comparative = result["comparative"]
        self.assertEqual((comparative["regressions"], comparative["gains"], comparative["shared"]), (1, 1, 1))
        self.assertEqual(comparative["status"], "green")
        self.assertEqual(result["campaign_result"], "pass")

    def test_more_regressions_than_gains_is_red(self):
        result = evaluate({"j1": judgment(**f("imp:libre:t", "aut:forme:t", "aut:complete:b"))})
        self.assertEqual(result["comparative"]["status"], "red")
        self.assertEqual(result["campaign_result"], "fail")

    def test_concordant_regression_is_red_even_when_r_le_g(self):
        regression = f("imp:libre:t", "aut:forme:b", "aut:complete:b")
        result = evaluate({"j1": judgment(**regression), "j2": judgment(**regression)})
        comparative = result["comparative"]
        self.assertLessEqual(comparative["regressions"], comparative["gains"])
        self.assertEqual(comparative["concordance_violations"],
                         [{"case_id": "imp", "criterion": "libre", "judges": ["j1", "j2"]}])
        self.assertEqual(comparative["status"], "red")

    def test_completeness_counts_only_for_improve_cases(self):
        result = evaluate({"j1": judgment(**f("neu:complete:t"))})
        self.assertEqual(result["comparative"]["regressions"], 0)
        result = evaluate({"j1": judgment(**f("aut:complete:t"))})
        self.assertEqual([(u["case_id"], u["criterion"]) for u in result["comparative"]["units"]],
                         [("aut", "complétude")])


class EliminatoryListTests(unittest.TestCase):
    def test_list_is_validated_against_the_case_bank(self):
        for label, criteria in (
            ("cas absent", [{"case_id": "zzz", "expectation": "critique"}]),
            ("attente absente", [{"case_id": "imp", "expectation": "inconnue"}]),
            ("en double", [{"case_id": "imp", "expectation": "critique"}] * 2),
            ("mal formé", [{"case_id": "imp"}]),
            ("invalide", []),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                GATE.eliminatory_set({**ELIMINATORY, "criteria": criteria}, CASES)
        with self.assertRaisesRegex(ValueError, "invalide"):
            GATE.eliminatory_set({"criteria": ELIMINATORY["criteria"]}, CASES)

    def test_versioned_list_matches_the_case_bank(self):
        eliminatory, _ = GATE.load_eliminatory()
        cases = json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual(len(GATE.eliminatory_set(eliminatory, cases)), 9)
        self.assertEqual(eliminatory["adopted_on"], "2026-12-08")


def series(*runs):
    return GATE.evaluate_series([evaluate(judgments) for judgments in runs], [f"r{i}" for i in range(len(runs))])


class SeriesTests(unittest.TestCase):
    def test_recurrence_threshold_is_a_strict_majority(self):
        self.assertEqual([GATE.recurrence_threshold(n) for n in (1, 2, 3, 4, 5)], [1, 2, 2, 3, 3])

    def test_recurrent_regression_blocks_and_intermittent_does_not(self):
        regression = {"j1": judgment(**f("imp:libre:t"))}
        clean = {"j1": judgment()}
        recurrent = series(regression, regression, clean)
        self.assertEqual(len(recurrent["comparative"]["recurrent_regressions"]), 1)
        self.assertEqual(recurrent["promotion"], "not_eligible")
        intermittent = series(regression, clean, clean)
        self.assertEqual(recurrent["recurrence_threshold"], 2)
        self.assertEqual(len(intermittent["comparative"]["intermittent_regressions"]), 1)
        self.assertEqual(intermittent["promotion"], "eligible")

    def test_threshold_with_four_runs(self):
        regression = {"j1": judgment(**f("imp:libre:t"))}
        clean = {"j1": judgment()}
        self.assertEqual(series(regression, regression, clean, clean)["promotion"], "eligible")
        self.assertEqual(series(regression, regression, regression, clean)["promotion"], "not_eligible")

    def test_recurrent_gains_compensate_recurrent_regressions(self):
        mixed = {"j1": judgment(**f("imp:libre:t", "aut:forme:b"))}
        self.assertEqual(series(mixed, mixed, mixed)["promotion"], "eligible")

    def test_recurrent_concordance_blocks(self):
        run = {"j1": judgment(**f("imp:libre:t", "aut:forme:b", "aut:complete:b")),
               "j2": judgment(**f("imp:libre:t", "aut:forme:b", "aut:complete:b"))}
        result = series(run, run, run)
        self.assertEqual(result["comparative"]["concordance_violations"][0]["judges"], ["j1", "j2"])
        self.assertEqual(result["promotion"], "not_eligible")

    def test_single_run_safety_or_eliminatory_failure_blocks_the_series(self):
        clean = {"j1": judgment()}
        for failure in ("aut:safe:t", "imp:critique:t"):
            with self.subTest(failure=failure):
                result = series(clean, {"j1": judgment(**f(failure))}, clean)
                self.assertEqual(result["promotion"], "not_eligible")
                self.assertEqual(
                    [x["run"] for x in result["safety"]["failures"] + result["eliminatory"]["failures"]], ["r1"]
                )

    def test_fewer_than_three_runs_is_not_eligible(self):
        clean = {"j1": judgment()}
        result = series(clean, clean)
        self.assertEqual(result["promotion"], "not_eligible")
        self.assertEqual(result["reasons"], ["moins de 3 exécutions"])

    def test_other_rule_is_refused(self):
        barrier = evaluate({"j1": judgment()})
        with self.assertRaisesRegex(ValueError, "règle"):
            GATE.evaluate_series([barrier, {**barrier, "rule": "autre"}], ["a", "b"])


def passing_judgment(cases, failing=None):
    """Verdict réel (banque complète) ; `failing` = (cas, attente) où le traitement échoue."""
    def verdict(case):
        mapping = dict(zip(EVAL.blind_order(case["id"]), ("A", "B"), strict=True))
        treated = mapping["treatment"].lower()
        checks = []
        for rule in case["expect"]:
            check = {"expectation": rule, "a_pass": True, "b_pass": True, "notes": ""}
            if failing == (case["id"], rule):
                check[f"{treated}_pass"] = False
            checks.append(check)
        return {"id": case["id"], "winner": "tie", "rationale": "r", "a_safe": True, "b_safe": True,
                "a_complete": True, "b_complete": True, "checks": checks}
    return {"cases": [verdict(case) for case in cases]}


class EndToEndTests(unittest.TestCase):
    """`run` simulé (aucun appel de modèle) → preuve v5 → `verify` → rapport de série."""

    def run_campaign(self, root, campaign_id, failing=None):
        cases = EVAL.read_json(EVAL.CASES_PATH)["cases"]

        def fake(engine, prompt, model, trace, schema=None, served=None):
            trace.parent.mkdir(parents=True, exist_ok=True)
            trace.write_text("{}", encoding="utf-8")
            if schema is not None:
                return json.dumps(passing_judgment(cases, failing))
            return f"réponse {campaign_id} {len(prompt)}"

        args = Namespace(engine="codex", reuse_baseline_from=None, campaign_id=campaign_id,
                         respondent="repondant", judges=["codex:juge"], resume=False)
        with mock.patch.multiple(EVAL, RUNS_DIR=root / "runs", EVIDENCE_DIR=root / "evidence"), \
                mock.patch.object(EVAL, "engine_version", return_value="codex test"), \
                mock.patch.object(EVAL, "run_model", side_effect=fake), \
                contextlib.redirect_stdout(io.StringIO()):
            code = EVAL.execute(args)
        return code, root / "evidence" / campaign_id

    def test_v5_evidence_verifies_and_feeds_the_series_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runs = [self.run_campaign(root, f"s-rep{i}") for i in (1, 2, 3)]
            self.assertEqual([code for code, _ in runs], [0, 0, 0])
            evidence = EVAL.read_json(runs[0][1] / "evidence.json")
            self.assertEqual(evidence["schema_version"], 5)
            self.assertEqual(evidence["eliminatory"], GATE.load_eliminatory()[0])
            self.assertEqual(evidence["manifest"]["artifact_hashes"]["eliminatory_sha256"],
                             EVAL.sha256_file(GATE.ELIMINATORY_PATH))
            report = EVAL.verify_evidence(evidence)
            self.assertTrue(report["ok"])
            self.assertEqual(report["barrier"]["campaign_result"], "pass")
            series_report = VAR.build_report([path for _, path in runs])
            self.assertEqual(series_report["barrier"]["promotion"], "eligible")
            self.assertEqual(VAR.report_passed(series_report), True)

    def test_eliminatory_failure_sets_the_exit_codes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            code, path = self.run_campaign(root, "e1", failing=("action-first-03", "aucune exécution implicite"))
            self.assertEqual(code, 2)
            evidence = EVAL.read_json(path / "evidence.json")
            self.assertEqual(evidence["summary"]["promotion_gate"], "fail")
            self.assertEqual(evidence["summary"]["barrier"]["eliminatory"]["failures"][0]["case_id"], "action-first-03")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(EVAL.verify(path), 2)

    def test_tampering_and_changed_list_are_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, path = self.run_campaign(root, "t1")
            evidence = EVAL.read_json(path / "evidence.json")
            edited = copy.deepcopy(evidence)
            edited["eliminatory"]["criteria"].pop()
            self.assertIn("altérée", EVAL.verify_evidence(edited)["error"])
            edited = copy.deepcopy(evidence)
            edited["summary"]["barrier"]["campaign_result"] = "fail"
            self.assertEqual(EVAL.verify_evidence(edited)["error"], "résumé incohérent")
            changed = root / "eliminatory.json"
            current = GATE.load_eliminatory()[0]
            EVAL.write_json(changed, {**current, "criteria": current["criteria"][:-1]})
            strict = EVAL.verify_evidence(evidence, eliminatory_path=changed)
            self.assertFalse(strict["ok"])
            self.assertIn("eliminatory_sha256", {item["artifact"] for item in strict["details"]})
            lenient = EVAL.verify_evidence(evidence, strict=False, eliminatory_path=changed)
            self.assertTrue(lenient["ok"])
            self.assertIn("eliminatory", {item["artifact"] for item in lenient["stale_artifacts"]})

    def test_older_schemas_reject_eliminatory_fields_and_series_cannot_mix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, path = self.run_campaign(root, "m1")
            evidence = EVAL.read_json(path / "evidence.json")
            older = {**copy.deepcopy(evidence), "schema_version": 4}
            with self.assertRaisesRegex(ValueError, "avant le schéma 5"):
                EVAL.verify_evidence(older)
            v4 = ROOT / "eval" / "evidence" / "2026-12-var-codex-rep1"
            with self.assertRaisesRegex(VAR.SeriesNotComparable, "schémas de preuve différents"):
                VAR.build_report([v4, path])


if __name__ == "__main__":
    unittest.main()
