"""Runtime dependency checks for MOBI generation.

Pillow is required because the converter opens every image to detect/rotate
horizontal pages.  Calibre's ``ebook-convert`` is required to build the final
MOBI file.
"""

from __future__ import annotations

from pathlib import Path

CALIBRE_EXECUTABLE = Path(r"C:\Program Files\Calibre2\ebook-convert.exe")


def has_pillow() -> bool:
    """Return True when Pillow can actually be imported."""
    try:
        import PIL  # noqa: F401
    except Exception:
        return False
    return True


def has_calibre() -> bool:
    """Return True when the expected Calibre executable exists."""
    return CALIBRE_EXECUTABLE.is_file()


def missing_dependencies() -> list[str]:
    """Return human-readable names of the missing conversion dependencies."""
    missing: list[str] = []
    if not has_pillow():
        missing.append("Pillow (install with: pip install pillow)")
    if not has_calibre():
        missing.append(f"Calibre ebook-convert (expected at: {CALIBRE_EXECUTABLE})")
    return missing
