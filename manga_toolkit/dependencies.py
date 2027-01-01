"""Runtime dependency checks for the local KCC conversion flow."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from .kcc_engine import KCC_MIN_VERSION

PROJECT_ROOT = Path(__file__).resolve().parent.parent
KCC_TOOLS_DIR = PROJECT_ROOT / "tools" / "kcc"
_KINDLEGEN_NAME = "kindlegen.exe" if os.name == "nt" else "kindlegen"


def _as_existing_file(path_text: Optional[str]) -> Optional[Path]:
    if not path_text:
        return None
    candidate = Path(path_text.strip()).expanduser()
    if candidate.is_file():
        return candidate
    return None


def _python_module_available() -> bool:
    try:
        return (
            importlib.util.find_spec("kindlecomicconverter.comic2ebook")
            is not None
        )
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _c2e_sort_key(path: Path) -> Tuple[Tuple[int, ...], str]:
    numbers = tuple(
        int(part) for part in re.findall(r"\d+", path.name)
    )
    return numbers, path.name.lower()


def find_kcc_cli() -> Optional[Path]:
    """Locate the KCC CLI executable or script.

    Search order:
    1. ``KCC_C2E_PATH`` environment variable
    2. ``<repo>/tools/kcc/kcc-c2e.exe``
    3. newest ``<repo>/tools/kcc/tool_cli_c2e_*.exe``
    4. ``kcc-c2e.exe`` / ``kcc-c2e`` / ``kcc-c2e.py`` on PATH
    5. the ``kindlecomicconverter.comic2ebook`` Python module
    """
    env_path = _as_existing_file(os.environ.get("KCC_C2E_PATH"))
    if env_path is not None:
        return env_path

    preferred = KCC_TOOLS_DIR / "kcc-c2e.exe"
    if preferred.is_file():
        return preferred

    if KCC_TOOLS_DIR.is_dir():
        candidates = sorted(
            (
                candidate
                for candidate in KCC_TOOLS_DIR.glob("tool_cli_c2e_*.exe")
                if candidate.is_file()
            ),
            key=_c2e_sort_key,
            reverse=True,
        )
        if candidates:
            return candidates[0]

    for name in ("kcc-c2e.exe", "kcc-c2e", "kcc-c2e.py"):
        found = shutil.which(name)
        if found:
            candidate = Path(found)
            if candidate.is_file():
                return candidate

    if _python_module_available():
        return Path(sys.executable)
    return None


def has_kcc() -> bool:
    """Return True when a KCC CLI was found."""
    return find_kcc_cli() is not None


def _previewer_candidates(base: Path) -> List[Path]:
    """Return likely KindleGen locations inside a Previewer install dir."""
    candidates = [
        base / _KINDLEGEN_NAME,
        base / "resources" / _KINDLEGEN_NAME,
        base / "resources" / "KFXGen" / "bin" / _KINDLEGEN_NAME,
        base / "resources" / "KindleGen" / _KINDLEGEN_NAME,
        base / "KindlePreviewerApp" / "resources" / "KFXGen" / "bin"
        / _KINDLEGEN_NAME,
    ]
    if base.is_dir():
        try:
            for found in base.rglob(_KINDLEGEN_NAME):
                if found not in candidates:
                    candidates.append(found)
        except OSError:
            pass
    return candidates


def _kindlegen_search_paths() -> List[Path]:
    paths: List[Path] = []

    env_text = os.environ.get("KINDLEGEN_PATH")
    if env_text and env_text.strip():
        env_path = Path(env_text.strip()).expanduser()
        if env_path.is_dir():
            paths.append(env_path / _KINDLEGEN_NAME)
        else:
            paths.append(env_path)

    # KindleGen downloaded manually and placed in the folder KCC uses too.
    if os.name == "nt":
        paths.append(Path("C:/Tools") / _KINDLEGEN_NAME)

    for env_name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base_text = os.environ.get(env_name)
        if not base_text:
            continue
        base = Path(base_text)
        for previewer_dir in (
            base / "Amazon" / "Kindle Previewer 3",
            base / "Kindle Previewer 3",
            base / "KindlePreviewerApp",
        ):
            if previewer_dir.is_dir():
                paths.extend(_previewer_candidates(previewer_dir))

    # Microsoft Store installation of Kindle Previewer (used by KCC itself).
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        windows_apps = Path(program_files) / "WindowsApps"
        try:
            packages = sorted(windows_apps.glob("KindlePreviewerApp_*"))
        except OSError:
            packages = []
        for package in packages:
            paths.extend(_previewer_candidates(package))

    for name in (_KINDLEGEN_NAME, "kindlegen"):
        found = shutil.which(name)
        if found:
            paths.append(Path(found))
    return paths


def find_kindlegen() -> Optional[Path]:
    """Locate Amazon KindleGen (required for MOBI output)."""
    for candidate in _kindlegen_search_paths():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def has_kindlegen() -> bool:
    """Return True when KindleGen is available."""
    return find_kindlegen() is not None


def missing_dependencies(output_format: str = "MOBI") -> List[str]:
    """Return human-readable instructions for missing conversion tools."""
    missing: List[str] = []
    if find_kcc_cli() is None:
        missing.append(
            f"KCC CLI (v{KCC_MIN_VERSION} or newer) not found. "
            "Download the standalone executable "
            f"'tool_cli_c2e_{KCC_MIN_VERSION}_AMD64.exe' from "
            "https://github.com/ciromattia/kcc/releases and save it as "
            f"'{KCC_TOOLS_DIR / 'kcc-c2e.exe'}' (or set KCC_C2E_PATH)."
        )
    if "MOBI" in (output_format or "").upper() and find_kindlegen() is None:
        missing.append(
            "KindleGen not found. Install Amazon Kindle Previewer 3 "
            "(or download KindleGen) and make sure 'kindlegen.exe' is on PATH, "
            "or set KINDLEGEN_PATH to the executable."
        )
    return missing
