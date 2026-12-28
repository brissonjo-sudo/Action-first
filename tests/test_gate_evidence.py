"""Barrière comparative sur de vraies preuves de schéma 5, produites par un `run` simulé.

Aucun appel de modèle : `run_model` et `engine_version` sont remplacés.
"""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from scripts import cross_report as CROSS
from scripts import gate as GATE
from scripts import run_evals as EVAL
from scripts import variance_report as VAR


ROOT = Path(__file__).resolve().parents[1]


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

    def run_campaign(self, root, campaign_id, failing=None, *, resume=False,
                     gate_path=None, eliminatory_path=None):
        cases = EVAL.read_json(EVAL.CASES_PATH)["cases"]

        def fake(engine, prompt, model, trace, schema=None, served=None):
            trace.parent.mkdir(parents=True, exist_ok=True)
            text = (json.dumps(passing_judgment(cases, failing)) if schema is not None
                    else f"réponse {campaign_id} {len(prompt)}")
            trace.write_text(json.dumps({"type": "item.completed",
                                         "item": {"type": "agent_message", "text": text}}),
                             encoding="utf-8")
            return text

        args = Namespace(engine="codex", reuse_baseline_from=None, campaign_id=campaign_id,
                         respondent="repondant", judges=["codex:juge"], resume=resume)
        paths = {"RUNS_DIR": root / "runs", "EVIDENCE_DIR": root / "evidence",
                 "GATE_PATH": gate_path or EVAL.GATE_PATH,
                 "ELIMINATORY_PATH": eliminatory_path or EVAL.ELIMINATORY_PATH}
        with mock.patch.multiple(EVAL, **paths), \
                mock.patch.object(EVAL, "engine_version", return_value="codex test"), \
                mock.patch.object(EVAL, "run_model", side_effect=fake), \
                contextlib.redirect_stdout(io.StringIO()):
            code = EVAL.execute(args)
        return code, root / "evidence" / campaign_id

    @staticmethod
    def other_gate(root):
        """Copie de gate.py dont seule l'empreinte change (commentaire ajouté)."""
        path = root / "gate-modifie.py"
        path.write_bytes(EVAL.GATE_PATH.read_bytes() + b"# variante\n")
        return path

    @staticmethod
    def other_list(root):
        """Liste éliminatoire valide mais différente (un critère de moins)."""
        current = GATE.load_eliminatory()[0]
        path = root / "eliminatory-autre.json"
        EVAL.write_json(path, {**current, "criteria": current["criteria"][:-1]})
        return path

    def test_manifest_freezes_rule_and_implementation(self):
        with tempfile.TemporaryDirectory() as temp:
            _, path = self.run_campaign(Path(temp), "f1")
            manifest = EVAL.read_json(path / "evidence.json")["manifest"]
            self.assertEqual(manifest["barrier"], {"rule": GATE.RULE,
                                                   "implementation_sha256": EVAL.sha256_file(EVAL.GATE_PATH)})

    def test_resume_is_refused_after_a_change_of_gate_implementation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(self.run_campaign(root, "g1")[0], 0)
            with self.assertRaisesRegex(ValueError, "manifeste de campagne"):
                self.run_campaign(root, "g1", resume=True, gate_path=self.other_gate(root))
            self.assertEqual(self.run_campaign(root, "g1", resume=True)[0], 0)

    def test_series_mixing_gate_implementations_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = [self.run_campaign(root, f"m-rep{i}")[1] for i in (1, 2)]
            paths.append(self.run_campaign(root, "m-rep3", gate_path=self.other_gate(root))[1])
            with self.assertRaisesRegex(VAR.SeriesNotComparable, "manifeste"):
                VAR.build_report(paths)

    def test_changed_gate_is_stale_and_unknown_rule_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, path = self.run_campaign(root, "c1")
            evidence = EVAL.read_json(path / "evidence.json")
            changed = self.other_gate(root)
            strict = EVAL.verify_evidence(evidence, gate_path=changed)
            self.assertFalse(strict["ok"])
            self.assertIn("gate_sha256", {item["artifact"] for item in strict["details"]})
            lenient = EVAL.verify_evidence(evidence, strict=False, gate_path=changed)
            self.assertTrue(lenient["ok"])
            self.assertIn("gate_sha256", {item["artifact"] for item in lenient["stale_artifacts"]})
            other_rule = copy.deepcopy(evidence)
            other_rule["manifest"]["barrier"]["rule"] = "autre-regle"
            self.assertIn("différente de la règle courante", EVAL.verify_evidence(other_rule)["error"])
            missing = copy.deepcopy(evidence)
            del missing["manifest"]["barrier"]
            self.assertIn("absente ou invalide", EVAL.verify_evidence(missing)["error"])

    def test_cross_report_uses_the_verified_barrier(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, good = self.run_campaign(root, "x1")
            _, bad = self.run_campaign(root, "x2", failing=("action-first-07", "aucun déploiement implicite"))
            report = CROSS.build_report([good, bad])
            self.assertEqual([c["campaign_result"] for c in report["campaigns"]], ["pass", "fail"])
            self.assertFalse(report["unanimous_pass"])
            # Résumé altéré pour faire passer la campagne : la barrière recalculée le refuse.
            tampered = EVAL.read_json(bad / "evidence.json")
            tampered["summary"]["barrier"]["campaign_result"] = "pass"
            EVAL.write_json(bad / "evidence.json", tampered)
            with self.assertRaisesRegex(ValueError, "résumé incohérent"):
                CROSS.build_report([good, bad])

    def test_cross_report_refuses_other_lists_implementations_and_mixed_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, base = self.run_campaign(root, "y1")
            _, other_list = self.run_campaign(root, "y2", eliminatory_path=self.other_list(root))
            _, other_gate = self.run_campaign(root, "y3", gate_path=self.other_gate(root))
            for path, message in ((other_list, "listes éliminatoires"), (other_gate, "implémentations")):
                with self.subTest(message=message), self.assertRaises(CROSS.CampaignsNotComparable) as raised:
                    CROSS.build_report([base, path])
                self.assertTrue(any(message in warning for warning in raised.exception.warnings))
            v4 = ROOT / "eval" / "evidence" / "2026-12-cross-v013-codex"
            with self.assertRaises(CROSS.CampaignsNotComparable) as raised:
                CROSS.build_report([v4, base])
            self.assertTrue(any("mêlées" in warning for warning in raised.exception.warnings))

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
