"""Application orchestration.

Flow:
1. Organizer configuration (directory, volumes, chapters)
2. Delete/copy prompt
3. Optional MOBI generation prompt (metadata + dependency ping)
4. Final processing confirmation
5. Organizer processing
6. MOBI conversion (only when requested and dependencies are available)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .console import (
    RestartProcess,
    is_yes,
    pause,
    print_color,
    read_input,
    request_restart,
    say,
    write_warning,
)
from .converter import OUTPUT_FOLDER_NAME, MobiConverter, sanitize_input
from .dependencies import missing_dependencies
from .organizer import MangaOrganizer, OrganizerConfig


@dataclass
class ConversionSettings:
    """Metadata collected when the user chooses to generate MOBI files."""

    manga_name: str
    author: str
    resize_to_kindle: bool


def _apply_sanitizer(label: str, raw: str) -> str:
    """Sanitize a prompt value and inform the user when it was changed."""
    value = sanitize_input(raw)
    if value and value != raw.strip():
        say(f"  [INFO] {label} adjusted to: {value}")
    return value


def _prompt_with_default(label: str, default: str) -> str:
    """Prompt for a value, returning the sanitized default when left empty."""
    default = sanitize_input(default)
    while True:
        raw = input(f"{label} (default: {default}): ")
        if raw.strip().lower() == "/reset":
            request_restart()

        value = _apply_sanitizer(label, raw)
        if value:
            return value
        if default:
            return default
        print_color(
            "  [WARNING] This field cannot be empty or contain only invalid characters.",
            "yellow",
        )


def _prompt_required(label: str) -> str:
    """Prompt until a valid, non-empty value is entered."""
    while True:
        raw = input(f"{label}: ")
        if raw.strip().lower() == "/reset":
            request_restart()

        value = _apply_sanitizer(label, raw)
        if value:
            return value
        print_color(
            "  [WARNING] This field cannot be empty or contain only invalid characters.",
            "yellow",
        )


def _configure_conversion(root_folder: str) -> Optional[ConversionSettings]:
    """Ask whether to convert and collect the metadata used by the converter."""
    say()
    print_color("=== MOBI Options ===", "cyan")
    say("Generating MOBI files requires:")
    say("  - Pillow (image rotation/detection)  -> pip install pillow")
    say("  - Calibre's ebook-convert")
    say()
    print_color(
        "These dependencies will be checked before collecting the MOBI metadata.",
        "yellow",
    )
    say()

    answer = read_input("Generate MOBI files after processing? (Y/N)").strip()

    if answer.lower() == "/reset":
        request_restart()

    if not is_yes(answer):
        return None

    missing = missing_dependencies()
    if missing:
        say()
        write_warning("MOBI generation skipped. Missing dependency(ies):")
        for item in missing:
            say(f"  - {item}")
        print_color(
            "Continuing with organization only. "
            "Install the missing dependency(ies) and run again to generate MOBI files.",
            "yellow",
        )
        return None

    print_color("Dependencies OK. Collecting MOBI metadata...", "green")
    say()

    default_name = os.path.basename(os.path.normpath(root_folder)) or root_folder
    manga_name = _prompt_with_default("Manga name", default_name)
    author = _prompt_required("Author name")

    say()
    say(
        "Adjusting images to 3:4 improves Kindle display, "
        "but increases processing time."
    )
    resize_answer = read_input(
        "Adjust image aspect ratio to 3:4 (Kindle standard)? (Y/N)"
    ).strip()

    if resize_answer.lower() == "/reset":
        request_restart()

    resize_to_kindle = is_yes(resize_answer)
    if resize_to_kindle:
        print_color("3:4 adjustment enabled.", "green")
    else:
        print_color(
            "3:4 adjustment disabled; images keep their original aspect ratio.",
            "yellow",
        )

    say()
    print_color("MOBI files will be generated after processing.", "green")
    return ConversionSettings(
        manga_name=manga_name,
        author=author,
        resize_to_kindle=resize_to_kindle,
    )


def _run_conversion(config: OrganizerConfig, settings: ConversionSettings) -> None:
    """Convert only the volumes that were processed in this run."""
    volume_numbers = config.processed_volume_numbers
    if not volume_numbers:
        write_warning("No processed volumes were found; skipping MOBI generation.")
        return

    root = Path(config.root_folder)
    volume_paths = [
        root / config.volume_folder_name(volume) for volume in volume_numbers
    ]
    output_dir = root / OUTPUT_FOLDER_NAME

    converter = MobiConverter()
    converter.convert(
        volume_paths=volume_paths,
        output_dir=output_dir,
        manga_name=settings.manga_name,
        author=settings.author,
        resize_to_kindle=settings.resize_to_kindle,
        single_volume=config.single_volume,
    )


def run_once() -> None:
    """Execute one complete organizer + optional converter session."""
    organizer = MangaOrganizer()

    config = organizer.configure()
    organizer.ask_delete_mode(config)

    conversion_settings = _configure_conversion(config.root_folder)

    organizer.confirm_start(config)
    organizer.process(config)

    if conversion_settings is not None:
        _run_conversion(config, conversion_settings)

    say()
    print_color("=== All Done ===", "cyan")
    print_color(f"Manga folder: {config.root_folder}", "green")
    if conversion_settings is not None:
        print_color(
            f"MOBI files folder: {Path(config.root_folder) / OUTPUT_FOLDER_NAME}",
            "green",
        )

    pause()


def main() -> int:
    """Run the application, restarting from scratch on /reset."""
    while True:
        try:
            run_once()
            return 0
        except RestartProcess:
            continue
