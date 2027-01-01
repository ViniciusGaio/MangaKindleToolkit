"""MOBI conversion using the local KCC CLI engine."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path
from typing import Iterable, List, Optional

from .console import ProgressBar, print_color, say, write_warning
from .kcc_command import KCCCommandBuilder
from .kcc_config import ConversionConfig, load_config
from .kcc_engine import KCCEngine
from .kcc_formats import IMAGE_EXTENSIONS, default_output_extension
from .kcc_input import list_page_images, prepare_volume_staging

# Folder created inside the manga directory to hold the generated MOBI files.
OUTPUT_FOLDER_NAME = "Mobi Files"


# ============================================
# Pure helpers
# ============================================
def sanitize_input(text: str) -> str:
    """Normalize user input to a safe value.

    - Removes accents (e.g. "ç" -> "c", "á" -> "a")
    - Removes control characters
    - Replaces Windows-invalid filename characters (/ \\ : * ? " < > |) with "-"
    - Collapses repeated whitespace
    """
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[\x00-\x1f]", "", text)
    text = re.sub(r'[<>:"/\\|?*]', "-", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def sanitize_filename(name: str) -> str:
    """Remove characters that are not allowed in Windows filenames."""
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name)
    return sanitized.strip().rstrip(". ")


def get_image_number(filename: str) -> int:
    """Extract the image number from a filename (e.g. '001.png' -> 1)."""
    try:
        return int(Path(filename).stem)
    except ValueError:
        return 99999


def extract_volume_number(volume_name: str) -> str:
    """Extract the volume number from a folder name (e.g. 'Volume 1' -> '1')."""
    match = re.search(r"(\d+)", volume_name)
    return match.group(1) if match else volume_name


def build_title(manga_name: str, volume_name: str) -> str:
    """Build the title used in metadata and in the output filename.

    The folder name decides whether the volume suffix is present:

    - ``Volume`` (single volume) -> just the manga name
    - ``Volume 3`` -> ``<manga name> Vol 3``
    """
    if not re.search(r"\d", volume_name):
        return manga_name
    return f"{manga_name} Vol {extract_volume_number(volume_name)}"


def volume_sort_key(volume_path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)", volume_path.name)
    # The bare "Volume" folder (single volume) sorts first.
    number = int(match.group(1)) if match else 0
    return number, volume_path.name.lower()


def _remove_tree(path: Path) -> None:
    def _onerror(func, target, _exc_info):
        try:
            os.chmod(target, 0o700)
            func(target)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=_onerror)


# ============================================
# Converter
# ============================================
class KCCConverter:
    """Convert already-structured volume folders into MOBI/configured files."""

    def __init__(
        self,
        config: Optional[ConversionConfig] = None,
        engine: Optional[KCCEngine] = None,
    ) -> None:
        self.config = config if config is not None else load_config()
        self.engine = engine if engine is not None else KCCEngine()

    def convert(
        self,
        volume_paths: Iterable[Path],
        output_dir: Path,
        manga_name: str,
        author: str,
    ) -> List[str]:
        """Convert every existing volume folder and return generated files."""
        volumes = sorted(
            (Path(path) for path in volume_paths if Path(path).is_dir()),
            key=volume_sort_key,
        )

        if not volumes:
            write_warning("No volume folders found for conversion.")
            return []

        output_dir = Path(output_dir)
        if output_dir.exists() and not output_dir.is_dir():
            write_warning(
                f"Cannot create output folder '{output_dir}': "
                "a file with that name already exists. Rename or remove it "
                "and try again."
            )
            return []

        capabilities = self.engine.capabilities()
        compatibility_issues = self.engine.check_compatibility(self.config)
        if compatibility_issues:
            write_warning("Conversion blocked: configuration incompatible with KCC.")
            for issue in compatibility_issues:
                say(f"  - {issue.message()}")
            return []

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            write_warning(f"Cannot create output folder '{output_dir}': {exc}")
            return []

        say()
        print_color("=== KCC Conversion ===", "cyan")
        print_color(f"{len(volumes)} volume(s) to convert.", "yellow")

        generated: List[str] = []
        for volume_index, volume in enumerate(volumes, start=1):
            try:
                files = self._process_volume(
                    volume,
                    output_dir,
                    manga_name,
                    author,
                    capabilities,
                    volume_index=volume_index,
                    volume_total=len(volumes),
                )
            except Exception as exc:  # one bad volume must not abort the rest
                write_warning(
                    f"Volume '{volume.name}' skipped due to an unexpected "
                    f"error: {exc}"
                )
                files = []
            generated.extend(files)

        say()
        if generated:
            print_color(f"Generated files: {len(generated)}", "green")
        else:
            print_color("No files were generated.", "yellow")

        return generated

    def _process_volume(
        self,
        volume_path: Path,
        output_dir: Path,
        manga_name: str,
        author: str,
        capabilities,
        volume_index: int = 1,
        volume_total: int = 1,
    ) -> List[str]:
        volume_name = volume_path.name
        title = build_title(manga_name, volume_name)

        builder = KCCCommandBuilder(self.config, capabilities)
        builder.set_title(title).set_author(author).set_output_dir(output_dir)
        command = builder.apply_all()
        if command.incompatibilities:
            write_warning(f"Volume '{volume_name}' was not converted:")
            for issue in command.incompatibilities:
                say(f"  - {issue.message()}")
            return []

        images = list_page_images(volume_path)
        total = len(images)
        selected_total = total - command.skip_first - command.skip_last
        if total == 0:
            write_warning(f"No images found in {volume_path}")
            return []
        if selected_total <= 0:
            write_warning(
                f"No usable images in volume '{volume_name}' "
                "(Skip first/last removed all pages)."
            )
            return []

        print_color(
            f"Processing [{volume_index}/{volume_total}] {volume_name} "
            f"({title}) - {selected_total} image(s)",
            "cyan",
        )

        stage_root = Path(tempfile.mkdtemp(prefix="manga_kcc_stage_"))
        progress = ProgressBar()
        progress.start()
        try:
            last_stage_report = [0]

            def _on_staging_progress(done: int, total: int) -> None:
                step = max(1, total // 40)
                if done != total and done - last_stage_report[0] < step:
                    return
                last_stage_report[0] = done
                fraction = done / float(total) if total else 1.0
                percent = 1.0 + 4.0 * fraction
                progress.update(
                    percent=percent,
                    ceiling=percent,
                    status=f"Staging images ({done}/{total})",
                )

            def _on_kcc_progress(percent: float, status: str) -> None:
                mapped = 6.0 + 93.0 * (max(0.0, percent) / 100.0)
                progress.update(
                    percent=mapped,
                    ceiling=mapped + 4.0,
                    status=status,
                )

            progress.update(
                percent=1.0,
                ceiling=2.0,
                status="Preparing page staging...",
            )
            staging = prepare_volume_staging(
                volume_path,
                skip_first=command.skip_first,
                skip_last=command.skip_last,
                temp_root=stage_root,
                progress_callback=_on_staging_progress,
            )
            extension = default_output_extension(
                self.config.output_format,
                self.config.device_profile,
            )
            output_name = f"{sanitize_filename(title)}{extension}"
            files = self.engine.convert(
                volume_dir=staging,
                title=title,
                author=author,
                command=command,
                output_dir=output_dir,
                output_name=output_name,
                progress_callback=_on_kcc_progress,
                total_pages=selected_total,
            )
            progress.finish("Done")
            if len(files) > 1:
                write_warning(
                    f"KCC generated {len(files)} split files for "
                    f"'{volume_name}'; all were saved to '{output_dir.name}'."
                )
            for generated_file in files:
                print_color(f"  -> {generated_file.name}", "green")
            return [str(path) for path in files]
        except BaseException:
            progress.abort("Stopped")
            raise
        finally:
            _remove_tree(stage_root)


# Backwards-compatible name used by app.py and older integrations.
MobiConverter = KCCConverter
