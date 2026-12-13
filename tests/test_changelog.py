"""CHANGELOG.md : une seule source pour la fenêtre de mise à jour (notes de
release) et le « Quoi de neuf » affiché au premier lancement d'une version."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.services.changelog_service import changelog_path, section_for, should_show_whats_new

ROOT = Path(__file__).resolve().parents[1]

SAMPLE = """# Nouveautés

Intro qui n'appartient à aucune version.

## 1.3.0-evo.5 — 14 décembre 2026

### Corrections
- Correctif evo.

## 1.3.0

- Grosse version.

## 1.2.9

"""


def test_section_for_extracts_exact_version() -> None:
    assert section_for(SAMPLE, "1.3.0-evo.5") == "### Corrections\n- Correctif evo."
    assert section_for(SAMPLE, "1.3.0") == "- Grosse version."


def test_section_for_missing_or_empty_is_none() -> None:
    assert section_for(SAMPLE, "1.4.0") is None
    assert section_for(SAMPLE, "1.2.9") is None
    assert section_for(SAMPLE, "1.3") is None
    assert section_for("", "1.3.0") is None


def test_real_changelog_is_bundled_and_covers_this_release() -> None:
    assert changelog_path() == ROOT / "CHANGELOG.md"
    text = changelog_path().read_text(encoding="utf-8")
    assert section_for(text, "1.3.0")
    assert section_for(text, "1.3.0-evo.5")
    assert "CHANGELOG.md" in (ROOT / "grabzdia.spec").read_text(encoding="utf-8")


def _notes(tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "release_notes.py"), tag],
        capture_output=True, text=True, encoding="utf-8", cwd=ROOT,
    )


def test_release_notes_tool_prints_the_tag_section() -> None:
    result = _notes("v1.3.0-evo.5")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == section_for(changelog_path().read_text(encoding="utf-8"), "1.3.0-evo.5")


def test_release_notes_tool_fails_without_a_section() -> None:
    result = _notes("v9.9.9")
    assert result.returncode == 1
    assert "9.9.9" in result.stderr


def test_should_show_whats_new_rules() -> None:
    notes = "- x"
    assert should_show_whats_new("1.2.3", "1.3.0", notes, first_install=False, wrapped_shown=False)
    assert should_show_whats_new("", "1.3.0", notes, first_install=False, wrapped_shown=False)
    assert not should_show_whats_new("1.3.0", "1.3.0", notes, first_install=False, wrapped_shown=False)
    assert not should_show_whats_new("1.2.3", "1.3.0", None, first_install=False, wrapped_shown=False)
    assert not should_show_whats_new("", "1.3.0", notes, first_install=True, wrapped_shown=False)
    assert not should_show_whats_new("1.2.3", "1.3.0", notes, first_install=False, wrapped_shown=True)
