import json
import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_build_release():
    spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ContractTests(unittest.TestCase):
    def test_manifests_and_skill_are_consistent(self) -> None:
        codex = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        claude = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        skill = (ROOT / "skills" / "action-first" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(codex["name"], "action-first")
        self.assertEqual(claude["name"], "action-first")
        self.assertIn("name: action-first", skill)
        self.assertIn("uniquement quand l'utilisateur invoque Action First", skill)

    def test_codex_invocation_is_explicit(self) -> None:
        config = (ROOT / "skills" / "action-first" / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", config)

    def test_required_content_is_not_sacrificed(self) -> None:
        raw = (ROOT / "skills" / "action-first" / "SKILL.md").read_text(encoding="utf-8")
        skill = " ".join(raw.split())
        self.assertIn("conserver toutes les étapes et informations nécessaires", skill)
        self.assertIn("confirmation explicite", skill)
        self.assertIn("cible exacte", skill)
        self.assertIn("étape adjacente comme obligatoire", skill)
        self.assertIn("au moins deux actions", skill)
        self.assertIn("poser d'abord une seule question ciblée", skill)
        self.assertIn("suppositions sur les accès", skill)
        self.assertIn("ne jamais retirer un élément demandé", skill)
        self.assertIn("(voir règle 9)", skill)

    def test_plugin_versions_match(self) -> None:
        codex = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        claude = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(codex["version"], claude["version"])

    def test_release_archive_is_reproducible(self) -> None:
        module = load_build_release()
        with tempfile.TemporaryDirectory() as temp_dir:
            _, first = module.build(Path(temp_dir))
            _, second = module.build(Path(temp_dir))
        self.assertEqual(first, second)

    def test_release_archive_includes_codex_config(self) -> None:
        module = load_build_release()
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path, _ = module.build(Path(temp_dir))
            with zipfile.ZipFile(archive_path) as archive:
                names = archive.namelist()
                config = archive.read("action-first/agents/openai.yaml").decode("utf-8")
        self.assertIn("action-first/SKILL.md", names)
        self.assertIn("action-first/agents/openai.yaml", names)
        self.assertIn("allow_implicit_invocation: false", config)

    def test_release_archive_metadata_is_platform_independent(self) -> None:
        module = load_build_release()
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path, _ = module.build(Path(temp_dir))
            with zipfile.ZipFile(archive_path) as archive:
                infos = archive.infolist()
        names = [info.filename for info in infos]
        self.assertEqual(names, sorted(names))
        self.assertLess(names.index("action-first/SKILL.md"), names.index("action-first/agents/openai.yaml"))
        for info in infos:
            self.assertEqual(info.create_system, 3, info.filename)

    def test_release_archive_does_not_depend_on_the_compression_library(self) -> None:
        # zlib et zlib-ng (Python 3.14 sous Windows) produisent des flux différents.
        module = load_build_release()
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path, _ = module.build(Path(temp_dir))
            with zipfile.ZipFile(archive_path) as archive:
                infos = archive.infolist()
        for info in infos:
            self.assertEqual(info.compress_type, zipfile.ZIP_STORED, info.filename)

    def test_release_payload_normalizes_line_endings(self) -> None:
        module = load_build_release()
        with tempfile.TemporaryDirectory() as temp_dir:
            lf = Path(temp_dir) / "lf.md"
            crlf = Path(temp_dir) / "crlf.md"
            lf.write_bytes(b"line one\nline two\n")
            crlf.write_bytes(b"line one\r\nline two\r\n")
            self.assertEqual(module.canonical_payload(lf), module.canonical_payload(crlf))
            self.assertEqual(module.canonical_payload(lf), b"line one\nline two\n")


if __name__ == "__main__":
    unittest.main()
