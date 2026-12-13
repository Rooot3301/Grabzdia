"""Imprime les notes de release d'un tag, tirées de CHANGELOG.md.

Utilisé par le workflow de release : `python tools/release_notes.py v1.3.0 > notes.md`.
Échoue (code 1) si la version n'a pas de section, pour ne jamais publier une
release sans nouveautés lisibles dans la fenêtre de mise à jour.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.changelog_service import section_for  # noqa: E402
from tools.set_version import version_from_tag  # noqa: E402


def main(argv: list[str]) -> int:
    # Accents lisibles dans le journal du workflow comme dans le fichier de notes.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if len(argv) != 2:
        print("usage: release_notes.py <tag>", file=sys.stderr)
        return 2
    version = version_from_tag(argv[1])
    notes = section_for((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    if notes is None:
        print(f"CHANGELOG.md n'a pas de section « ## {version} » : ajoutez-la avant de publier.", file=sys.stderr)
        return 1
    print(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
