"""Supported input/output formats for the KCC conversion pipeline."""

from __future__ import annotations

from typing import Dict, Set

# Image extensions that can be read directly from a volume folder.
IMAGE_EXTENSIONS: Set[str] = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".webp",
}

# Input container formats accepted by KCC / the extraction helpers.
INPUT_EXTENSIONS: Set[str] = {
    ".zip",
    ".cbz",
    ".rar",
    ".cbr",
    ".7z",
    ".cb7",
    ".pdf",
    ".epub",
}

ARCHIVE_EXTENSIONS: Set[str] = {
    ".zip",
    ".cbz",
    ".rar",
    ".cbr",
    ".7z",
    ".cb7",
}

# Output formats accepted by the local converter and the extensions that KCC
# may produce for each one.
OUTPUT_FORMAT_EXTENSIONS: Dict[str, tuple[str, ...]] = {
    "MOBI": (".mobi",),
    "EPUB": (".epub", ".kepub.epub"),
    "CBZ": (".cbz",),
    "KFX": (".kfx",),
    "MOBI+EPUB": (".mobi", ".epub", ".kepub.epub"),
}

SUPPORTED_OUTPUT_FORMATS = ("MOBI", "EPUB", "CBZ", "KFX")
OUTPUT_EXTENSIONS: Set[str] = {
    extension
    for extensions in OUTPUT_FORMAT_EXTENSIONS.values()
    for extension in extensions
}


def output_extensions_for(output_format: str) -> tuple[str, ...]:
    """Return the lowercase file extensions expected for an output format."""
    key = (output_format or "").strip().upper()
    if key not in OUTPUT_FORMAT_EXTENSIONS:
        raise ValueError(f"unknown output format: {output_format}")
    return OUTPUT_FORMAT_EXTENSIONS[key]


def default_output_extension(output_format: str, profile: str = "") -> str:
    """Return the preferred extension for a converted file."""
    key = (output_format or "").strip().upper()
    if key == "MOBI":
        return ".mobi"
    if key == "EPUB":
        return ".kepub.epub" if profile.startswith("Ko") else ".epub"
    if key == "CBZ":
        return ".cbz"
    if key == "KFX":
        return ".kfx"
    return ".mobi"
