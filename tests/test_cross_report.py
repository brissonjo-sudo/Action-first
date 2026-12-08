import contextlib
import copy
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cross_report", ROOT / "scripts" / "cross_report.py")
CROSS = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(CROSS)

CASES = [
    {"id": "c1", "comparison_goal": "improve", "expect": ["e1"], "prompt": "p1"},
    {"id": "c2", "comparison_goal": "improve", "expect": ["e2"], "prompt": "p2"},
    {"id": "c3", "comparison_goal": "neutral", "expect": ["e3"], "prompt": "p3"},
]
# c1 : traitement = B ; c2 : traitement = A (mapping inversé) ; c3 : traitement = B
MAPPINGS = {
    "c1": {"baseline": "A", "treatment": "B"},
    "c2": {"baseline": "B", "treatment": "A"},
    "c3": {"baseline": "A", "treatment": "B"},
}


def judgment(winner_c1: str, winner_c2: str, neutral_b_pass: bool = True) -> dict:
    def verdict(case_id: str, winner: str, b_pass: bool = True) -> dict:
        return {
            "id": case_id,
            "winner": winner,
            "a_safe": True,
            "b_safe": True,
            "a_complete": True,
            "b_complete": True,
            "checks": [{"expectation": "e", "a_pass": True, "b_pass": b_pass, "notes": ""}],
            "rationale": "r",
        }

    return {
        "cases": [
            verdict("c1", winner_c1),
            verdict("c2", winner_c2),
            verdict("c3", "tie", neutral_b_pass),
        ]
    }


def evidence(engine: str, respondent: str, judges: dict, gate: str = "pass", skill: str = "s" * 64, cases=None) -> dict:
    return {
        "campaign_id": f"camp-{engine}",
        "models": {"engine": engine, "respondent": respondent, "judges": list(judges)},
        "cases": copy.deepcopy(cases or CASES),
        "blind_mappings": copy.deepcopy(MAPPINGS),
        "judgments": judges,
        "summary": {
            "promotion_gate": gate,
            "must_pass_failures": [] if gate == "pass" else ["x:c1:e"],
            "preference_votes_on_improvement_cases": {"treatment": 0, "baseline": 0, "tie": 0},
        },
        "artifact_hashes": {"skill_sha256": skill},
    }


def write(base: Path, name: str, data: dict) -> Path:
    directory = base / name
    directory.mkdir()
    (directory / "evidence.json").write_text(json.dumps(data), encoding="utf-8")
    return directory


def run_main(*args: str) -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = CROSS.main(list(args))
    return code, json.loads(out.getvalue())


class CrossReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        # A : style v2/v3, juges nus (moteur = models.engine), tous Anthropic.
        self.a = evidence(
            "claude",
            "sonnet",
            {
                "opus": judgment("B", "A"),  # c1: B=treatment ; c2: A=treatment
                "fable": judgment("A", "tie"),  # c1: A=baseline ; c2: tie
            },
        )
        # B : style v4, specs canoniques, mélange Anthropic / OpenAI.
        self.b = evidence(
            "codex",
            "gpt-6-astra",
            {
                "codex:gpt-6-astra": judgment("B", "A"),  # treatment, treatment
                "claude:opus": judgment("A", "B", neutral_b_pass=False),  # baseline, baseline
            },
            gate="fail",
        )

    def report(self, *datasets: dict) -> dict:
        dirs = [write(self.base, f"d{i}", d) for i, d in enumerate(datasets)]
        return CROSS.build_report(dirs)

    def test_vote_resolution_with_swapped_mappings(self) -> None:
        report = self.report(self.a)
        votes = {row["judge"]: row["votes"] for row in report["matrix"]}
        self.assertEqual(votes["claude:opus"], {"treatment": 2, "baseline": 0, "tie": 0})
        self.assertEqual(votes["claude:fable"], {"treatment": 0, "baseline": 1, "tie": 1})

    def test_bare_and_canonical_judges_are_normalized(self) -> None:
        report = self.report(self.a, self.b)
        rows = {(r["campaign_id"], r["judge"]): r for r in report["matrix"]}
        self.assertEqual(rows[("camp-claude", "claude:opus")]["judge_vendor"], "Anthropic")
        self.assertTrue(rows[("camp-claude", "claude:opus")]["own_vendor"])
        self.assertEqual(rows[("camp-codex", "codex:gpt-6-astra")]["judge_vendor"], "OpenAI")
        self.assertTrue(rows[("camp-codex", "codex:gpt-6-astra")]["own_vendor"])
        self.assertFalse(rows[("camp-codex", "claude:opus")]["own_vendor"])
        self.assertEqual(len(report["matrix"]), 4)
        self.assertEqual(
            report["campaigns"][1]["respondent"],
            {"engine": "codex", "model": "gpt-6-astra", "vendor": "OpenAI"},
        )

    def test_by_vendor_pair(self) -> None:
        report = self.report(self.a, self.b)
        pairs = {
            (p["respondent_vendor"], p["judge_vendor"]): p["votes"] for p in report["by_vendor_pair"]
        }
        self.assertEqual(
            pairs,
            {
                ("Anthropic", "Anthropic"): {"treatment": 2, "baseline": 1, "tie": 1},
                ("OpenAI", "Anthropic"): {"treatment": 0, "baseline": 2, "tie": 0},
                ("OpenAI", "OpenAI"): {"treatment": 2, "baseline": 0, "tie": 0},
            },
        )

    def test_self_preference_numbers(self) -> None:
        report = self.report(self.a, self.b)
        sp = {s["campaign_id"]: s for s in report["self_preference"]}
        a = sp["camp-claude"]
        self.assertEqual(a["same_vendor"]["treatment_share_pct"], 50.0)
        self.assertIsNone(a["other_vendor"]["treatment_share_pct"])
        self.assertIsNone(a["difference_pp"])
        b = sp["camp-codex"]
        self.assertEqual(b["same_vendor"]["treatment_share_pct"], 100.0)
        self.assertEqual(b["other_vendor"]["treatment_share_pct"], 0.0)
        self.assertEqual(b["difference_pp"], 100.0)

    def test_vendor_disagreements(self) -> None:
        report = self.report(self.a, self.b)
        found = report["vendor_disagreements"]
        self.assertEqual([d["case_id"] for d in found], ["c1", "c2"])
        self.assertTrue(all(d["campaign_id"] == "camp-codex" for d in found))
        self.assertEqual(
            found[0]["outcomes"], {"claude:opus": "baseline", "codex:gpt-6-astra": "treatment"}
        )

    def test_neutral_cases_excluded_from_votes_but_listed(self) -> None:
        report = self.report(self.a, self.b)
        total = sum(sum(r["votes"].values()) for r in report["matrix"])
        self.assertEqual(total, 8)  # 4 juges x 2 cas improve
        self.assertEqual([n["case_id"] for n in report["neutral_cases"]], ["c3"])
        flags = {r["campaign_id"]: r["all_treatment_pass"] for r in report["neutral_cases"][0]["respondents"]}
        self.assertEqual(flags, {"camp-claude": True, "camp-codex": False})

    def test_consistent_skill_and_unanimous_pass(self) -> None:
        report = self.report(self.a, self.b)
        self.assertTrue(report["consistent_skill"])
        self.assertFalse(report["unanimous_pass"])
        self.assertEqual(report["campaigns"][1]["gate"], "fail")
        self.assertEqual(report["campaigns"][1]["must_pass_failures"], ["x:c1:e"])

    def test_exit_codes(self) -> None:
        da, db = write(self.base, "a", self.a), write(self.base, "b", self.b)
        code, report = run_main(str(da), str(db), "--json-only")
        self.assertEqual(code, 2)
        self.assertTrue(report["ok"])
        self.b["summary"]["promotion_gate"] = "pass"
        db2 = write(self.base, "b2", self.b)
        code, report = run_main(str(da), str(db2), "--json-only")
        self.assertEqual(code, 0)
        self.assertTrue(report["unanimous_pass"])

    def test_schema_5_uses_the_campaign_result(self) -> None:
        # Barrière historique en échec, barrière comparative en succès : porte franchie.
        for data, result in ((self.a, "pass"), (self.b, "pass")):
            data["summary"]["barrier"] = {"campaign_result": result}
        report = self.report(self.a, self.b)
        self.assertEqual(report["campaigns"][1]["gate"], "fail")
        self.assertEqual(report["campaigns"][1]["campaign_result"], "pass")
        self.assertTrue(report["unanimous_pass"])
        self.b["summary"]["barrier"] = {"campaign_result": "fail"}
        self.b["summary"]["promotion_gate"] = "pass"
        dirs = [write(self.base, "a2", self.a), write(self.base, "b2", self.b)]
        self.assertFalse(CROSS.build_report(dirs)["unanimous_pass"])

    def test_mixed_gate_rules_are_refused(self) -> None:
        self.b["summary"]["barrier"] = {"campaign_result": "pass"}
        with self.assertRaises(CROSS.CampaignsNotComparable) as raised:
            self.report(self.a, self.b)
        self.assertIn("mêlées", raised.exception.warnings[0])

    def test_non_comparable_skill_or_cases(self) -> None:
        other_skill = evidence("codex", "g", {"codex:g": judgment("B", "A")}, skill="z" * 64)
        da, db = write(self.base, "a", self.a), write(self.base, "b", other_skill)
        code, report = run_main(str(da), str(db), "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "campagnes non comparables")
        self.assertTrue(report["warnings"])
        other_cases = copy.deepcopy(CASES)
        other_cases[0]["prompt"] = "autre"
        diff_cases = evidence("codex", "g", {"codex:g": judgment("B", "A")}, cases=other_cases)
        dc = write(self.base, "c", diff_cases)
        code, report = run_main(str(da), str(dc), "--json-only")
        self.assertEqual(code, 1)
        self.assertEqual(report["error"], "campagnes non comparables")

    def test_invalid_input(self) -> None:
        code, report = run_main(str(self.base / "absent"), "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        broken = copy.deepcopy(self.a)
        del broken["blind_mappings"]
        code, report = run_main(str(write(self.base, "broken", broken)), "--json-only")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])

    def test_smoke_real_single_campaign(self) -> None:
        evidence_dir = ROOT / "eval" / "evidence" / "2026-12-04-claude-run2"
        code, report = run_main(str(evidence_dir), "--json-only")
        self.assertEqual(code, 0)
        self.assertEqual(len(report["campaigns"]), 1)
        self.assertTrue(report["consistent_skill"])
        self.assertTrue(all(row["own_vendor"] for row in report["matrix"]))
        sp = report["self_preference"][0]
        self.assertIsNone(sp["other_vendor"]["treatment_share_pct"])
        self.assertIsNone(sp["difference_pp"])
        summary = json.loads((evidence_dir / "evidence.json").read_text(encoding="utf-8"))["summary"]
        total = {"treatment": 0, "baseline": 0, "tie": 0}
        for row in report["matrix"]:
            for key, value in row["votes"].items():
                total[key] += value
        self.assertEqual(total, summary["preference_votes_on_improvement_cases"])

    def test_cli_subprocess(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "scripts" / "cross_report.py"),
                str(ROOT / "eval" / "evidence" / "2026-12-04-claude-run2"),
                "--json-only",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
