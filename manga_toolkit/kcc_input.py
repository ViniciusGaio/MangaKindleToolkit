"""Local input preparation helpers ported from kcc-cloud."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Set

from .kcc_formats import ARCHIVE_EXTENSIONS, IMAGE_EXTENSIONS


class KCCInputError(ValueError):
    """Raised when a volume/archive cannot be prepared for KCC."""


def natural_sort_key(value: str) -> tuple:
    """Return a natural sorting key (numbers compare numerically)."""
    parts = re.split(r"(\d+)", value.casefold())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
        if part != ""
    )


def list_page_images(
    directory: Path,
    extensions: Optional[Set[str]] = None,
) -> List[Path]:
    """List image files in ``directory`` in natural/numeric order."""
    directory = Path(directory)
    allowed = extensions or IMAGE_EXTENSIONS
    if not directory.is_dir():
        return []
    images = [
        item
        for item in directory.iterdir()
        if item.is_file() and item.suffix.lower() in allowed
    ]
    images.sort(key=lambda item: (natural_sort_key(item.name), item.name))
    return images


def _require_tool(candidates: Sequence[str], purpose: str) -> str:
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    names = "/".join(candidates)
    raise KCCInputError(
        f"Extraction tool not found for {purpose}: {names}. "
        "Install it and make sure it is on PATH."
    )


def extract_zip(archive_path: Path, temp_dir: Path) -> Path:
    """Extract a ZIP/CBZ archive into a dedicated directory."""
    archive_path = Path(archive_path)
    temp_dir = Path(temp_dir)
    nested_dir = temp_dir / archive_path.stem
    nested_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path, "r") as zip_ref:
            zip_ref.extractall(nested_dir)
    except (zipfile.BadZipFile, OSError) as exc:
        shutil.rmtree(nested_dir, ignore_errors=True)
        raise KCCInputError(f"Failed to extract ZIP/CBZ '{archive_path.name}': {exc}") from exc
    return nested_dir


def extract_7z(archive_path: Path, temp_dir: Path) -> Path:
    """Extract a 7Z/CB7 archive using the local 7z executable."""
    archive_path = Path(archive_path)
    temp_dir = Path(temp_dir)
    nested_dir = temp_dir / archive_path.stem
    tool = _require_tool(("7z", "7za", "7zr"), "7Z/CB7")
    nested_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [tool, "x", f"-o{nested_dir}", str(archive_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        shutil.rmtree(nested_dir, ignore_errors=True)
        raise KCCInputError(f"Failed to run 7z: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        shutil.rmtree(nested_dir, ignore_errors=True)
        raise KCCInputError(f"Failed to extract 7Z/CB7 '{archive_path.name}': {detail}")
    return nested_dir


def extract_rar(archive_path: Path, temp_dir: Path) -> Path:
    """Extract a RAR/CBR archive using unrar when available, else 7z."""
    archive_path = Path(archive_path)
    temp_dir = Path(temp_dir)
    nested_dir = temp_dir / archive_path.stem
    if shutil.which("unrar"):
        tool = _require_tool(("unrar",), "RAR/CBR")
        command = [tool, "x", "-y", str(archive_path), str(nested_dir) + os.sep]
    else:
        tool = _require_tool(("7z", "7za", "7zr"), "RAR/CBR")
        command = [tool, "x", f"-o{nested_dir}", str(archive_path)]
    nested_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        shutil.rmtree(nested_dir, ignore_errors=True)
        raise KCCInputError(f"Failed to run RAR extractor: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        shutil.rmtree(nested_dir, ignore_errors=True)
        raise KCCInputError(f"Failed to extract RAR/CBR '{archive_path.name}': {detail}")
    return nested_dir


def _extract_archive(archive_path: Path, temp_dir: Path) -> Path:
    suffix = archive_path.suffix.lower()
    if suffix in {".zip", ".cbz"}:
        return extract_zip(archive_path, temp_dir)
    if suffix in {".7z", ".cb7"}:
        return extract_7z(archive_path, temp_dir)
    if suffix in {".rar", ".cbr"}:
        return extract_rar(archive_path, temp_dir)
    raise KCCInputError(f"Unsupported archive format: {archive_path.suffix}")


def unwrap_nested_archives(
    extracted_dir: Path,
    max_depth: int = 10,
) -> Path:
    """Recursively unwrap archives that contain a single nested archive."""
    current_dir = Path(extracted_dir)
    depth = 0
    while depth < max_depth:
        all_files = [
            item for item in current_dir.rglob("*") if item.is_file()
        ]
        if not all_files:
            break
        if len(all_files) > 1:
            break
        single_file = all_files[0]
        if single_file.suffix.lower() not in ARCHIVE_EXTENSIONS:
            break
        extraction_root = Path(
            tempfile.mkdtemp(
                prefix=f"unwrapped_{depth + 1}_",
                dir=str(current_dir.parent),
            )
        )
        try:
            current_dir = _extract_archive(single_file, extraction_root)
        except Exception:
            # Keep the current directory (the archive itself) if extraction fails.
            shutil.rmtree(extraction_root, ignore_errors=True)
            break
        depth += 1
    return current_dir


def prepare_volume_staging(
    volume_dir: Path,
    skip_first: int = 0,
    skip_last: int = 0,
    temp_root: Optional[Path] = None,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Create a staging directory with sequentially named page images.

    ``skip_first``/``skip_last`` are applied locally because KCC v13.0.4 has
    no CLI flags for them.  A dedicated staging directory is always created
    (using hard links when possible, otherwise copies), avoiding non-image
    files in the source folder and never modifying the original volume.
    """
    if skip_first < 0 or skip_last < 0:
        raise KCCInputError("skip_first and skip_last must be greater than or equal to 0.")
    volume_dir = Path(volume_dir)
    if not volume_dir.is_dir():
        raise KCCInputError(f"Volume folder not found: {volume_dir}")

    images = list_page_images(volume_dir)
    total = len(images)
    if total == 0 or skip_first + skip_last >= total:
        raise KCCInputError(
            f"No usable images in volume '{volume_dir.name}'."
        )

    end = total - skip_last if skip_last else total
    selected = images[skip_first:end]
    if not selected:
        raise KCCInputError(
            f"No usable images in volume '{volume_dir.name}'."
        )

    if temp_root is None:
        temp_root = Path(tempfile.gettempdir())
    temp_root = Path(temp_root)
    temp_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="staging_", dir=str(temp_root)))
    try:
        for index, source in enumerate(selected, start=1):
            destination = staging / f"{index:04d}{source.suffix}"
            try:
                os.link(source, destination)
            except OSError:
                shutil.copy2(source, destination)
            if progress_callback is not None:
                try:
                    progress_callback(index, len(selected))
                except Exception:
                    pass
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging


# Compatibility aliases matching the kcc-cloud helper names.
process_zip = extract_zip
process_7z = extract_7z
process_rar = extract_rar
