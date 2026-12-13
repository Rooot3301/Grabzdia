from __future__ import annotations

from typing import Any


def decode_output(data: Any) -> str:
    """Décode la sortie d'un QProcess (QByteArray, ou bytes dans les tests).

    `bytes(QByteArray)` fonctionne à l'exécution, mais les stubs PySide6 ne le
    déclarent pas : le paramètre est typé `Any` pour que mypy l'accepte.
    """
    return bytes(data).decode("utf-8", "replace")
