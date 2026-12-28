import json
import re
import struct
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / ".claude-plugin"


def load(name: str) -> dict:
    return json.loads((PLUGIN_DIR / name).read_text(encoding="utf-8"))


def version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


class ClaudePluginTests(unittest.TestCase):
    def test_marketplace_is_pinned_to_a_published_version(self) -> None:
        marketplace = load("marketplace.json")
        entry = marketplace["plugins"][0]
        source = entry["source"]
        self.assertTrue(marketplace["description"])
        self.assertEqual(entry["name"], load("plugin.json")["name"])
        self.assertEqual(source["repo"], "brissonjo-sudo/action-first")
        self.assertEqual(source["ref"], entry["version"])
        self.assertRegex(source["sha"], re.compile(r"^[0-9a-f]{40}$"))
        # La marketplace suit la publication : jamais en avance sur plugin.json.
        self.assertLessEqual(
            version_tuple(entry["version"]), version_tuple(load("plugin.json")["version"])
        )

    def test_icon_meets_directory_requirements(self) -> None:
        data = (PLUGIN_DIR / "icon.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual(width, height)
        self.assertTrue(512 <= width <= 2048)
        self.assertLess(len(data), 2 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
