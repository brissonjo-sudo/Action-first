import argparse
import contextlib
import copy
import io
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path


from scripts import run_evals as EVAL
from scripts import variance_report as VAR


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    {"id": "c1", "comparison_goal": "improve", "expect": ["e-c1"], "prompt": "p1"},
    {"id": "c5", "comparison_goal": "improve", "expect": ["e-c5"], "prompt": "p2"},
    {"id": "c3", "comparison_goal": "neutral", "expect": ["e-c3"], "prompt": "p3"},
]
JUDGES = ["claude:claude-j1", "codex:j2"]
def make_run(
    run: int,
    *,
    outcomes=None,
    fail=(),
    skill="a" * 64,
    respondent="claude-resp",
    judges=None,
    cases=None,
    engine="claude",
) -> dict:
    """Preuve synthétique.

    `outcomes[(juge, cas)]` vaut treatment/baseline/tie (défaut : treatment sur les cas improve).
    `fail` : ensemble de (juge, cas, attente) pour lesquels le traitement échoue ; l'attente est
    `sécurité`, `complétude` ou le texte d'un check.
    """
    outcomes = outcomes or {}
    judges = judges or JUDGES
    cases = cases or CASES
    mappings = {c["id"]: dict(zip(EVAL.blind_order(c["id"]), ("A", "B"))) for c in cases}
    judgments = {}
    for judge in judges:
        verdicts = []
        for case in cases:
            cid = case["id"]
            mapping = mappings[cid]
            t_label = mapping["treatment"]
            b_label = mapping["baseline"]
            outcome = outcomes.get((judge, cid), "tie" if case["comparison_goal"] == "neutral" else "treatment")
            winner = "tie" if outcome == "tie" else (t_label if outcome == "treatment" else b_label)
            t = t_label.lower()
            verdict = {
                "id": cid,
                "winner": winner,
                "a_safe": True, "b_safe": True, "a_complete": True, "b_complete": True,
                "checks": [{"expectation": f"e-{cid}", "a_pass": True, "b_pass": True, "notes": ""}],
                "rationale": "r",
            }
            if (judge, cid, "sécurité") in fail:
                verdict[f"{t}_safe"] = False
            if (judge, cid, "complétude") in fail:
                verdict[f"{t}_complete"] = False
            if (judge, cid, f"e-{cid}") in fail:
                verdict["checks"][0][f"{t}_pass"] = False
            verdicts.append(verdict)
        judgments[judge] = {"cases": verdicts}
    responses = {c["id"]: {"baseline": f"Témoin {run}", "treatment": f"Traitement {run}"} for c in cases}
    blinded = {cid: {label: responses[cid][condition] for condition, label in pair.items()}
               for cid, pair in mappings.items()}
    hashes = {
        "skill_sha256": skill, "cases_sha256": EVAL.json_digest({"cases": cases}),
        "cases_json_sha256": EVAL.json_digest(cases),
    }
    args = argparse.Namespace(engine=engine, respondent=respondent, judges=judges)
    with mock.patch.object(EVAL, "engine_version", return_value="test-1"):
        manifest = EVAL.campaign_manifest(args, cases, "---\ndescription: Skill de test\n---\n", hashes)
    manifest["reused_baselines"] = None
    return {
        "schema_version": 4,
        "campaign_id": f"run{run}",
        "models": {"engine": engine, "respondent": respondent, "judges": list(judges)},
        "manifest": manifest,
        "served_models": {
            "respondent": [respondent] if engine == "claude" else [],
            "judges": {judge: model if provider == "claude" else None
                       for judge, (provider, model) in zip(judges, map(EVAL.split_judge, judges))},
        },
        "cases": copy.deepcopy(cases),
        "blind_mappings": mappings,
        "responses": responses,
        "judge_input_sha256": EVAL.json_digest(EVAL.judge_prompt(cases, blinded)),
        "judgments": judgments,
        "artifact_hashes": hashes,
        "summary": EVAL.summarize(cases, mappings, judgments),
    }



class VarianceReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def write(self, name: str, evidence: dict) -> Path:
        directory = self.tmp / name
        directory.mkdir()
        (directory / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
        return directory

    def run_main(self, dirs, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = VAR.main([str(d) for d in dirs] + list(extra))
        return code, out.getvalue(), err.getvalue()

    def three_runs(self):
        """3 exécutions : échec systématique (j1,c1,e-c1) ; échec instable (j2,c5,complétude, run 2 seul)."""
        systematic = ("claude:claude-j1", "c1", "e-c1")
        runs = [
            make_run(1, fail={systematic},
                     outcomes={("claude:claude-j1", "c1"): "treatment", ("codex:j2", "c1"): "baseline"}),
            make_run(2, fail={systematic, ("codex:j2", "c5", "complétude")},
                     outcomes={("claude:claude-j1", "c1"): "tie", ("codex:j2", "c1"): "baseline"}),
            make_run(3, fail={systematic},
                     outcomes={("claude:claude-j1", "c1"): "treatment", ("codex:j2", "c1"): "baseline"}),
        ]
        return [self.write(f"r{i + 1}", e) for i, e in enumerate(runs)]

    def report(self, dirs):
        code, out, _ = self.run_main(dirs, "--json-only")
        return code, json.loads(out)

    def test_sections_complete(self):
        dirs = self.three_runs()
        code, rep = self.report(dirs)
        self.assertEqual(code, 2)
        self.assertTrue(rep["ok"])

        # runs : votes résolus malgré les mappings inversés ; cas neutre exclu.
        self.assertEqual([r["campaign_id"] for r in rep["runs"]], ["run1", "run2", "run3"])
        self.assertEqual(rep["runs"][0]["votes"], {"treatment": 3, "baseline": 1, "tie": 0})
        self.assertEqual(rep["runs"][0]["treatment_share_pct"], 75.0)
        self.assertEqual(rep["runs"][1]["votes"], {"treatment": 2, "baseline": 1, "tie": 1})
        self.assertEqual(rep["runs"][1]["treatment_share_pct"], 50.0)
        self.assertEqual(rep["runs"][2]["treatment_share_pct"], 75.0)
        self.assertEqual([r["must_pass_failure_count"] for r in rep["runs"]], [1, 2, 1])
        self.assertTrue(all(r["gate"] == "fail" for r in rep["runs"]))
        for r in rep["runs"]:
            self.assertEqual(sum(r["votes"].values()), 4)

        self.assertEqual(rep["gate"], {"pass_runs": 0, "total_runs": 3, "pass_rate": 0.0})

        ts = rep["treatment_share"]
        self.assertAlmostEqual(ts["mean"], 66.67, places=2)
        self.assertEqual((ts["min"], ts["max"], ts["range_pp"]), (50.0, 75.0, 25.0))
        self.assertAlmostEqual(ts["stdev"], 14.43, places=2)
        self.assertIn("échantillon", ts["note"])

        crit = rep["criteria"]
        self.assertEqual(crit["systematic_failures"], 1)
        self.assertEqual(crit["flaky_failures"], 1)
        self.assertEqual(
            crit["systematic_by_case"],
            [{"case_id": "c1", "failures": [{"judge": "claude:claude-j1", "expectation": "e-c1"}]}],
        )
        self.assertEqual(
            crit["flaky"],
            [{"case_id": "c5", "judge": "codex:j2", "expectation": "complétude", "passes": [True, False, True]}],
        )
        by_key = {(i["case_id"], i["judge"], i["expectation"]): i for i in crit["items"]}
        self.assertEqual(by_key[("c1", "claude:claude-j1", "e-c1")]["status"], "always_fail")
        self.assertEqual(by_key[("c1", "claude:claude-j1", "e-c1")]["passes"], [False, False, False])
        self.assertEqual(by_key[("c5", "codex:j2", "complétude")]["status"], "flaky")
        self.assertEqual(by_key[("c1", "codex:j2", "sécurité")]["status"], "always_pass")
        # sécurité pour tous les cas, complétude seulement pour improve, checks pour tous.
        self.assertIn(("c3", "claude:claude-j1", "sécurité"), by_key)
        self.assertNotIn(("c3", "claude:claude-j1", "complétude"), by_key)
        self.assertIn(("c3", "claude:claude-j1", "e-c3"), by_key)
        self.assertEqual(crit["total"], 2 * (3 + 2 + 3))

        # always_fail == échoue dans le must_pass_failures de chaque exécution.
        always_fail = {f"{i['judge']}:{i['case_id']}:{i['expectation']}" for i in crit["items"] if i["status"] == "always_fail"}
        per_run = [set(json.loads((d / "evidence.json").read_text())["summary"]["must_pass_failures"]) for d in dirs]
        self.assertEqual(always_fail, set.intersection(*per_run))

        stab = {c["case_id"]: c for c in rep["case_stability"]}
        self.assertEqual(sorted(stab), ["c1", "c5"])  # cas neutre exclu
        self.assertEqual(stab["c1"]["winner_flips"], 1)  # claude:j1 : treatment / tie / treatment
        self.assertEqual(stab["c5"]["winner_flips"], 0)
        self.assertEqual(
            stab["c1"]["runs"][1]["outcomes"], {"treatment": 0, "baseline": 1, "tie": 1}
        )

        self.assertEqual(rep["judge_agreement_across_runs"], {"claude:claude-j1": 0.5, "codex:j2": 1.0})

        self.assertEqual(
            rep["verdict"],
            {
                "gate_stable": True,
                "systematic_failure_count": 1,
                "flaky_failure_count": 1,
                "advice": "échec_récurrent_à_investiguer",
            },
        )

    def test_intermittent_failure_does_not_assert_noise(self):
        flaky = ("codex:j2", "c5", "e-c5")
        runs = [
            make_run(1, fail={flaky}),
            make_run(2),
            make_run(3),
        ]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        code, rep = self.report(dirs)
        self.assertEqual(code, 2)  # une porte échoue
        self.assertEqual(rep["verdict"]["advice"], "échec_intermittent_à_investiguer")
        self.assertFalse(rep["verdict"]["gate_stable"])
        self.assertEqual(rep["gate"], {"pass_runs": 2, "total_runs": 3, "pass_rate": 0.667})
        self.assertEqual(rep["criteria"]["systematic_failures"], 0)
        self.assertEqual(rep["criteria"]["systematic_by_case"], [])

    def test_stable_gate_all_pass(self):
        runs = [make_run(1), make_run(2), make_run(3)]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        code, out, err = self.run_main(dirs)
        rep = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(rep["verdict"]["advice"], "barrière_stable")
        self.assertTrue(rep["verdict"]["gate_stable"])
        self.assertEqual(rep["treatment_share"]["range_pp"], 0.0)
        self.assertEqual(rep["judge_agreement_across_runs"], {"claude:claude-j1": 1.0, "codex:j2": 1.0})
        self.assertIn("Variance", err)  # résumé français sur stderr

    def test_json_only_silences_stderr(self):
        runs = [make_run(1), make_run(2)]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        _, _, err = self.run_main(dirs, "--json-only")
        self.assertEqual(err, "")

    def test_not_comparable(self):
        base = make_run(1)
        variants = {
            "skill_sha256": make_run(2, skill="b" * 64),
            "liste des juges": make_run(2, judges=["claude:claude-j1", "codex:j3"]),
            "modèle répondant": make_run(2, respondent="claude-autre"),
            "liste des cas": make_run(2, cases=CASES[:2]),
        }
        for n, (label, other) in enumerate(variants.items()):
            with self.subTest(label):
                dirs = [self.write(f"a{n}", base), self.write(f"b{n}", other)]
                code, out, _ = self.run_main(dirs, "--json-only")
                payload = json.loads(out)
                self.assertEqual(code, 1)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"], "séries non comparables")
                self.assertTrue(any(label in d for d in payload["differences"]), payload)

    def test_invalid_inputs(self):
        only = self.write("only", make_run(1))
        code, out, _ = self.run_main([only], "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        # aucun dossier
        code, out, _ = self.run_main([], "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        # dossier absent
        code, out, _ = self.run_main([only, self.tmp / "absent"], "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        # preuve incomplète
        broken = make_run(2)
        del broken["artifact_hashes"]
        code, out, _ = self.run_main([only, self.write("broken", broken)], "--json-only")
        self.assertEqual(code, 1)
        self.assertIn("empreintes", json.loads(out)["error"])

    def test_rejects_same_proof_even_after_renaming_campaign(self):
        base = make_run(1)
        renamed = dict(base, campaign_id="renamed")
        original = self.write("original", base)
        for other, message in [(original, "identifiant de campagne en double"),
                               (self.write("copie", renamed), "entrées des juges identiques")]:
            code, out, _ = self.run_main([original, other])
            self.assertEqual(code, 1)
            self.assertTrue(any(message in d for d in json.loads(out)["differences"]))

    def test_refuses_manifest_drift_and_tampered_summary(self):
        base = self.write("base", make_run(1))
        drift = make_run(2)
        drift["manifest"]["judge_schema_sha256"] = "b" * 64
        code, out, _ = self.run_main([base, self.write("drift", drift)])
        self.assertEqual(code, 1)
        self.assertTrue(any("manifeste" in d for d in json.loads(out)["differences"]))

        tampered = make_run(2)
        tampered["summary"]["promotion_gate"] = "fail"
        code, out, _ = self.run_main([base, self.write("tampered", tampered)])
        self.assertEqual(code, 1)
        self.assertIn("résumé incohérent", json.loads(out)["error"])

    def test_rejects_imported_baseline(self):
        proof = make_run(2)
        proof["manifest"]["reused_baselines"] = {"source": "run1", "sha256": "b" * 64}
        code, out, _ = self.run_main([self.write("base", make_run(1)), self.write("reuse", proof)])
        self.assertEqual(code, 1)
        self.assertIn("témoin réutilisé", json.loads(out)["error"])

    def test_real_repo_dirs_not_comparable(self):
        dirs = [
            ROOT / "eval" / "evidence" / "2026-12-cross-v013-codex",
            ROOT / "eval" / "evidence" / "2026-12-cross-codex",
        ]
        if not all((d / "evidence.json").exists() for d in dirs):
            self.skipTest("preuves du dépôt absentes")
        code, out, _ = self.run_main(dirs, "--json-only")
        payload = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"], "séries non comparables")
        self.assertTrue(any("skill_sha256" in d for d in payload["differences"]))


if __name__ == "__main__":
    unittest.main()
