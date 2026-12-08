import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import blind_review as BR


ROOT = Path(__file__).resolve().parents[1]
CASE = "action-first-02"


def fake_evidence(run: int, *, engine="claude", treatment=None, case_id=CASE, prompt=None):
    tag = f"{'ab'[engine == 'codex']}{run}"  # repère neutre, sans nom de moteur
    return {
        "campaign_id": f"serie-{engine}-{run}",
        "models": {"engine": engine, "respondent": f"repondant-{engine}", "judges": [f"{engine}:juge-{engine}"]},
        "cases": [
            {"id": case_id, "comparison_goal": "improve", "expect": ["e"],
             "prompt": prompt or "Mode Action First. Explique en détail pourquoi une transaction SQL peut être annulée."},
        ],
        "responses": {
            case_id: {
                "baseline": f"Réponse première {tag} : contrainte violée, interblocage.",
                "treatment": treatment or f"Réponse seconde {tag} : ROLLBACK explicite, perte de connexion.",
            }
        },
    }


class FakeSeries:
    """Écrit des preuves factices dans un dossier temporaire."""

    def __init__(self, evidences):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        self.paths = []
        for index, evidence in enumerate(evidences):
            directory = self.root / f"preuve-{index}"
            directory.mkdir()
            (directory / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
            self.paths.append(directory)

    def close(self):
        self._dir.cleanup()


def series(n=6, **overrides):
    evidences = [fake_evidence(i + 1, engine=("claude" if i < n // 2 else "codex")) for i in range(n)]
    for index, evidence in overrides.items():
        evidences[int(index)] = evidence
    return FakeSeries(evidences)


def pair_blocks(document):
    """{numéro de paire: (texte X, texte Y)} extrait du document."""
    blocks = {}
    for match in re.finditer(r"## Paire (\d+)\n(.*?)(?=\n## Paire |\Z)", document, re.S):
        bodies = re.findall(r"(`{4,})markdown\n(.*?)\n\1", match.group(2), re.S)
        blocks[int(match.group(1))] = (bodies[0][1], bodies[1][1])
    return blocks


class BlindReviewTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(BR.run_evals, "verify_evidence", return_value={"ok": True})
        self.verify = patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, fake, seed="graine-a"):
        return BR.build(fake.paths, seed, CASE)

    def test_same_seed_same_output_other_seed_other_draw(self):
        fake = series()
        self.addCleanup(fake.close)
        first = self.build(fake)
        self.assertEqual(first, self.build(fake))
        other = self.build(fake, seed="graine-b")
        self.assertNotEqual(first[1]["pairs"], other[1]["pairs"])

    def test_key_maps_labels_to_conditions(self):
        fake = series()
        self.addCleanup(fake.close)
        document, key = self.build(fake)
        blocks = pair_blocks(document)
        self.assertEqual(sorted(blocks), [1, 2, 3, 4, 5, 6])
        sources = {str(path): json.loads((path / "evidence.json").read_text(encoding="utf-8")) for path in fake.paths}
        for entry in key["pairs"]:
            responses = sources[entry["evidence"]]["responses"][CASE]
            self.assertEqual({entry["X"], entry["Y"]}, {"baseline", "treatment"})
            x_text, y_text = blocks[entry["pair"]]
            self.assertEqual(x_text, responses[entry["X"]])
            self.assertEqual(y_text, responses[entry["Y"]])
        self.assertEqual(key["seed"], "graine-a")
        self.assertEqual(len({entry["evidence"] for entry in key["pairs"]}), 6)

    def test_document_has_grid_and_no_identifying_terms(self):
        fake = series()
        self.addCleanup(fake.close)
        document, key = self.build(fake)
        self.assertEqual(document.count("Exactitude technique SQL (0 à 4)"), 6)
        self.assertEqual(document.count("Préférence globale"), 7)  # consigne + 6 grilles
        self.assertIn("Explique en détail pourquoi une transaction SQL peut être annulée.", document)
        self.assertNotIn("graine-a", document)
        for term in ("Action First", "action-first", "baseline", "treatment", "témoin", "claude", "codex",
                     "repondant-", "juge-", "serie-"):
            self.assertNotIn(term.lower(), document.lower())

    def test_leak_in_a_response_is_refused(self):
        fake = series(**{"2": fake_evidence(3, treatment="Selon Claude, une transaction est annulée si…")})
        self.addCleanup(fake.close)
        with self.assertRaisesRegex(ValueError, "claude"):
            self.build(fake)

    def test_hyphenated_engine_name_is_refused(self):
        fake = series(**{"5": fake_evidence(6, engine="codex", treatment="Voir la note b-codex-2 sur le ROLLBACK.")})
        self.addCleanup(fake.close)
        with self.assertRaisesRegex(ValueError, "codex"):
            self.build(fake)

    def test_model_name_from_evidence_is_refused(self):
        fake = series(**{"0": fake_evidence(1, treatment="Comme le dit repondant-claude, un ROLLBACK…")})
        self.addCleanup(fake.close)
        with self.assertRaisesRegex(ValueError, "repondant-claude"):
            self.build(fake)

    def test_missing_case_is_refused(self):
        fake = series(**{"1": fake_evidence(2, case_id="action-first-07")})
        self.addCleanup(fake.close)
        with self.assertRaisesRegex(ValueError, "absent"):
            self.build(fake)

    def test_evidence_failing_verify_is_refused(self):
        fake = series()
        self.addCleanup(fake.close)
        self.verify.return_value = {"ok": False, "error": "résumé incohérent"}
        with self.assertRaisesRegex(ValueError, "résumé incohérent"):
            self.build(fake)

    def test_different_questions_are_refused(self):
        fake = series(**{"4": fake_evidence(5, engine="codex", prompt="Autre question.")})
        self.addCleanup(fake.close)
        with self.assertRaisesRegex(ValueError, "question"):
            self.build(fake)

    def test_key_inside_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "doc.md"
            key_path = ROOT / "cle-interdite.json"
            with self.assertRaisesRegex(ValueError, "hors du dépôt"):
                BR.write("doc\n", {"seed": "s"}, out, key_path)
            self.assertFalse(key_path.exists())
            self.assertFalse(out.exists())

    def test_main_writes_document_and_key(self):
        fake = series()
        self.addCleanup(fake.close)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "doc" / "relecture.md"
            key_path = Path(temp) / "cle" / "cle.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = BR.main([*map(str, fake.paths), "--seed", "s1", "--out", str(out), "--key", str(key_path)])
            self.assertEqual(code, 0, stdout.getvalue())
            key = json.loads(key_path.read_text(encoding="utf-8"))
            document = out.read_bytes()
            self.assertNotIn(b"\r\n", document)
            self.assertEqual(BR.hashlib.sha256(document).hexdigest(), key["document_sha256"])
            self.assertEqual(len(key["pairs"]), 6)

    def test_unpublished_evidence_gives_a_review_document(self):
        fake = series()
        self.addCleanup(fake.close)
        document, key = self.build(fake)
        self.assertEqual(key["mode"], "decision")
        self.assertTrue(document.startswith("# Relecture à l'aveugle, cas 02\n"))
        self.assertNotIn("démonstration", document.lower())

    def test_published_evidence_gives_a_demonstration(self):
        fake = series()
        self.addCleanup(fake.close)
        document, key = BR.build(fake.paths, "graine-a", CASE, published=True)
        self.assertEqual(key["mode"], "demonstration")
        self.assertTrue(document.startswith("# Démonstration du format de relecture, cas 02\n"))
        self.assertIn("ne doit pas servir à décider d'une promotion", document)
        self.assertIn("eval/review/README.md", document)
        # Seul l'en-tête change : les paires et leur tirage restent les mêmes.
        self.assertEqual(pair_blocks(document), pair_blocks(self.build(fake)[0]))

    def test_main_requires_seed(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            BR.main(["--out", "x.md", "--key", "k.json"])


class PublicationTests(unittest.TestCase):
    def test_tracked_evidence_is_published(self):
        self.assertTrue(BR.is_published(BR.DEFAULT_EVIDENCE[0]))

    def test_evidence_outside_repository_is_not_published(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(BR.is_published(Path(temp)))

    def test_untracked_evidence_inside_repository_is_not_published(self):
        # Une campagne neuve écrit dans eval/evidence/ sans être ajoutée à git.
        self.assertFalse(BR.is_published(ROOT / "eval" / "evidence" / "campagne-non-publiee"))


class RealSeriesTests(unittest.TestCase):
    """Les six preuves versionnées de la série de variance 0.1.3."""

    def test_real_series_builds_six_pairs_as_a_demonstration(self):
        document, key = BR.build(BR.DEFAULT_EVIDENCE, "graine-de-test")
        self.assertEqual(len(key["pairs"]), 6)
        self.assertEqual(len(pair_blocks(document)), 6)
        self.assertNotIn("Mode Action First", document)
        self.assertEqual({p["engine"] for p in key["pairs"]}, {"claude", "codex"})
        self.assertEqual(key["mode"], "demonstration")
        self.assertIn("Statut : démonstration du format.", document)


if __name__ == "__main__":
    unittest.main()
