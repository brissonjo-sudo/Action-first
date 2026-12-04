"""Build a deterministic ZIP containing the canonical Action First skill."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "action-first"
SOURCE = SKILL_DIR / "SKILL.md"
DIST = ROOT / "dist"
ARCHIVE_NAME = "action-first.zip"
ARCHIVE = DIST / ARCHIVE_NAME
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".json", ".txt"}
IGNORED_NAMES = {"__pycache__", ".DS_Store"}


def canonical_payload(source: Path) -> bytes:
    """Return UTF-8 content with platform-independent LF line endings."""
    text = source.read_text(encoding="utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def payload_for(path: Path) -> bytes:
    """Texte canonisé en LF ; tout autre fichier est copié tel quel."""
    if path.suffix.lower() in TEXT_SUFFIXES:
        return canonical_payload(path)
    return path.read_bytes()


def skill_files() -> list[Path]:
    """Tous les fichiers du skill, triés, sans caches ni métadonnées système."""
    return sorted(
        path
        for path in SKILL_DIR.rglob("*")
        if path.is_file()
        and not IGNORED_NAMES.intersection(path.relative_to(SKILL_DIR).parts)
    )


def build(dist: Path = DIST) -> tuple[Path, str]:
    dist.mkdir(exist_ok=True)
    archive_path = dist / ARCHIVE_NAME
    with zipfile.ZipFile(archive_path, "w") as archive:
        for path in skill_files():
            name = f"action-first/{path.relative_to(SKILL_DIR).as_posix()}"
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, payload_for(path))
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    (dist / "SHA256SUMS").write_text(
        f"{digest}  {archive_path.name}\n", encoding="utf-8", newline="\n"
    )
    return archive_path, digest


if __name__ == "__main__":
    archive, sha256 = build()
    print(f"{archive} {sha256}")
