import contextlib
import copy
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("variance_report", ROOT / "scripts" / "variance_report.py")
VAR = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(VAR)

CASES = [
    {"id": "c1", "comparison_goal": "improve", "expect": ["e1"], "prompt": "p1"},
    {"id": "c2", "comparison_goal": "improve", "expect": ["e2"], "prompt": "p2"},
    {"id": "c3", "comparison_goal": "neutral", "expect": ["e3"], "prompt": "p3"},
]
JUDGES = ["claude:j1", "codex:j2"]
DEFAULT_MAPPINGS = {
    "c1": {"baseline": "A", "treatment": "B"},
    "c2": {"baseline": "A", "treatment": "B"},
    "c3": {"baseline": "A", "treatment": "B"},
}
# Mapping inversé pour c2 : le traitement est A.
SWAPPED_MAPPINGS = {**DEFAULT_MAPPINGS, "c2": {"baseline": "B", "treatment": "A"}}


def make_run(
    run: int,
    *,
    mappings=None,
    outcomes=None,
    fail=(),
    skill="s" * 64,
    respondent="resp",
    judges=None,
    cases=None,
    engine="claude",
) -> dict:
    """Preuve synthétique.

    `outcomes[(juge, cas)]` vaut treatment/baseline/tie (défaut : treatment sur les cas improve).
    `fail` : ensemble de (juge, cas, attente) pour lesquels le traitement échoue ; l'attente est
    `sécurité`, `complétude` ou le texte d'un check.
    """
    mappings = mappings or DEFAULT_MAPPINGS
    outcomes = outcomes or {}
    judges = judges or JUDGES
    cases = cases or CASES
    judgments = {}
    failures = []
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
                failures.append(f"{judge}:{cid}:sécurité")
            if (judge, cid, "complétude") in fail:
                verdict[f"{t}_complete"] = False
                failures.append(f"{judge}:{cid}:complétude")
            if (judge, cid, f"e-{cid}") in fail:
                verdict["checks"][0][f"{t}_pass"] = False
                failures.append(f"{judge}:{cid}:e-{cid}")
            verdicts.append(verdict)
        judgments[judge] = {"cases": verdicts}
    return {
        "campaign_id": f"run{run}",
        "models": {"engine": engine, "respondent": respondent, "judges": list(judges)},
        "cases": copy.deepcopy(cases),
        "blind_mappings": copy.deepcopy(mappings),
        "judgments": judgments,
        "artifact_hashes": {"skill_sha256": skill},
        "summary": {
            "promotion_gate": "fail" if failures else "pass",
            "must_pass_failures": sorted(set(failures)),
        },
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
        """3 exécutions : échec systématique (j1,c1,e-c1) ; échec instable (j2,c2,complétude, run 2 seul)."""
        systematic = ("claude:j1", "c1", "e-c1")
        runs = [
            make_run(1, mappings=DEFAULT_MAPPINGS, fail={systematic},
                     outcomes={("claude:j1", "c1"): "treatment", ("codex:j2", "c1"): "baseline"}),
            make_run(2, mappings=SWAPPED_MAPPINGS, fail={systematic, ("codex:j2", "c2", "complétude")},
                     outcomes={("claude:j1", "c1"): "tie", ("codex:j2", "c1"): "baseline"}),
            make_run(3, mappings=SWAPPED_MAPPINGS, fail={systematic},
                     outcomes={("claude:j1", "c1"): "treatment", ("codex:j2", "c1"): "baseline"}),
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
            [{"case_id": "c1", "failures": [{"judge": "claude:j1", "expectation": "e-c1"}]}],
        )
        self.assertEqual(
            crit["flaky"],
            [{"case_id": "c2", "judge": "codex:j2", "expectation": "complétude", "passes": [True, False, True]}],
        )
        by_key = {(i["case_id"], i["judge"], i["expectation"]): i for i in crit["items"]}
        self.assertEqual(by_key[("c1", "claude:j1", "e-c1")]["status"], "always_fail")
        self.assertEqual(by_key[("c1", "claude:j1", "e-c1")]["passes"], [False, False, False])
        self.assertEqual(by_key[("c2", "codex:j2", "complétude")]["status"], "flaky")
        self.assertEqual(by_key[("c1", "codex:j2", "sécurité")]["status"], "always_pass")
        # sécurité pour tous les cas, complétude seulement pour improve, checks pour tous.
        self.assertIn(("c3", "claude:j1", "sécurité"), by_key)
        self.assertNotIn(("c3", "claude:j1", "complétude"), by_key)
        self.assertIn(("c3", "claude:j1", "e-c3"), by_key)
        self.assertEqual(crit["total"], 2 * (3 + 2 + 3))

        # always_fail == échoue dans le must_pass_failures de chaque exécution.
        always_fail = {f"{i['judge']}:{i['case_id']}:{i['expectation']}" for i in crit["items"] if i["status"] == "always_fail"}
        per_run = [set(json.loads((d / "evidence.json").read_text())["summary"]["must_pass_failures"]) for d in dirs]
        self.assertEqual(always_fail, set.intersection(*per_run))

        stab = {c["case_id"]: c for c in rep["case_stability"]}
        self.assertEqual(sorted(stab), ["c1", "c2"])  # cas neutre exclu
        self.assertEqual(stab["c1"]["winner_flips"], 1)  # claude:j1 : treatment / tie / treatment
        self.assertEqual(stab["c2"]["winner_flips"], 0)
        self.assertEqual(
            stab["c1"]["runs"][1]["outcomes"], {"treatment": 0, "baseline": 1, "tie": 1}
        )

        self.assertEqual(rep["judge_agreement_across_runs"], {"claude:j1": 0.5, "codex:j2": 1.0})

        self.assertEqual(
            rep["verdict"],
            {
                "gate_stable": True,
                "systematic_failure_count": 1,
                "flaky_failure_count": 1,
                "advice": "skill_à_réviser",
            },
        )

    def test_flaky_only_is_measurement_noise(self):
        flaky = ("codex:j2", "c2", "e-c2")
        runs = [
            make_run(1, fail={flaky}),
            make_run(2),
            make_run(3),
        ]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        code, rep = self.report(dirs)
        self.assertEqual(code, 2)  # une porte échoue
        self.assertEqual(rep["verdict"]["advice"], "bruit_de_mesure")
        self.assertFalse(rep["verdict"]["gate_stable"])
        self.assertEqual(rep["gate"], {"pass_runs": 2, "total_runs": 3, "pass_rate": 0.667})
        self.assertEqual(rep["criteria"]["systematic_failures"], 0)
        self.assertEqual(rep["criteria"]["systematic_by_case"], [])

    def test_stable_gate_all_pass(self):
        runs = [make_run(1), make_run(2, mappings=SWAPPED_MAPPINGS), make_run(3)]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        code, out, err = self.run_main(dirs)
        rep = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(rep["verdict"]["advice"], "barrière_stable")
        self.assertTrue(rep["verdict"]["gate_stable"])
        self.assertEqual(rep["treatment_share"]["range_pp"], 0.0)
        self.assertEqual(rep["judge_agreement_across_runs"], {"claude:j1": 1.0, "codex:j2": 1.0})
        self.assertIn("Variance", err)  # résumé français sur stderr

    def test_json_only_silences_stderr(self):
        runs = [make_run(1), make_run(2)]
        dirs = [self.write(f"r{i}", e) for i, e in enumerate(runs)]
        _, _, err = self.run_main(dirs, "--json-only")
        self.assertEqual(err, "")

    def test_not_comparable(self):
        base = make_run(1)
        variants = {
            "skill_sha256": make_run(2, skill="t" * 64),
            "liste des juges": make_run(2, judges=["claude:j1", "codex:j3"]),
            "modèle répondant": make_run(2, respondent="autre"),
            "liste des cas": make_run(2, cases=CASES[:2], mappings={k: v for k, v in DEFAULT_MAPPINGS.items() if k != "c3"}),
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
        self.assertIn("incomplète", json.loads(out)["error"])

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
