"""Generate assets/Grabzdia.ico from assets/logo.png.

Scales the PNG logo (1024 px, transparent) to several sizes with PySide6 (no extra dependency)
and packs them into a multi-resolution Windows .ico file (PNG-compressed
entries, supported by Vista and later). Run from the project root:

    python assets/make_icon.py
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

SIZES = [16, 24, 32, 48, 64, 128, 256]


def render_png(source: QImage, size: int) -> bytes:
    image = source.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    storage = QByteArray()
    buffer = QBuffer(storage)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(storage)


def build_ico(pngs: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(pngs))
    entries = bytearray()
    offset = 6 + 16 * len(pngs)
    payload = bytearray()
    for size, data in pngs:
        dimension = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        payload += data
    return bytes(header) + bytes(entries) + bytes(payload)


def main() -> int:
    root = Path(__file__).resolve().parent
    logo = root / "logo.png"
    target = root / "Grabzdia.ico"
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    _ = app  # keep the application alive while rendering
    source = QImage(str(logo))
    if source.isNull():
        print(f"Image invalide : {logo}", file=sys.stderr)
        return 1
    source = source.convertToFormat(QImage.Format.Format_ARGB32)
    pngs = [(size, render_png(source, size)) for size in SIZES]
    target.write_bytes(build_ico(pngs))
    print(f"Écrit {target} ({target.stat().st_size} octets, {len(SIZES)} tailles)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
