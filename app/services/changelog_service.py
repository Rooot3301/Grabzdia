"""Lecture de CHANGELOG.md, source unique des nouveautés.

Le même texte sert aux notes de release GitHub (tools/release_notes.py, donc à
la fenêtre de mise à jour) et au « Quoi de neuf » du premier lancement.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.utils.paths import resource_root


def changelog_path() -> Path:
    return resource_root() / "CHANGELOG.md"


def section_for(text: str, version: str) -> str | None:
    """Contenu de la section `## <version>` (titre exclu), None si absente ou vide.

    La version doit correspondre exactement : `1.3.0` ne prend pas `1.3.0-evo.5`.
    Le titre peut porter une suite (« ## 1.3.0 — 14 décembre 2026 »).
    """
    header = re.compile(rf"^##[ \t]+{re.escape(version)}(?:[ \t].*)?$", re.MULTILINE)
    match = header.search(text)
    if match is None:
        return None
    following = re.compile(r"^##[ \t]", re.MULTILINE).search(text, match.end())
    body = text[match.end(): following.start() if following else len(text)].strip()
    return body or None


def load_section(version: str) -> str | None:
    """Section de la version depuis le CHANGELOG.md livré ; None si illisible."""
    try:
        return section_for(changelog_path().read_text(encoding="utf-8"), version)
    except OSError:
        return None


def should_show_whats_new(
    last_seen: str, version: str, notes: str | None, *, first_install: bool, wrapped_shown: bool
) -> bool:
    """Une fois par version : jamais à la première installation (l'accueil
    suffit), ni quand le Wrapped vient de s'ouvrir (il présente déjà la version)."""
    return bool(notes) and last_seen != version and not first_install and not wrapped_shown
