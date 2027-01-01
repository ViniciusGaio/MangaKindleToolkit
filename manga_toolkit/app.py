"""Application orchestration.

Flow:
1. Organizer configuration (directory, volumes, chapters)
2. Delete/copy prompt
3. Optional MOBI conversion prompt (config + dependency/capability checks +
   metadata)
4. Final processing confirmation
5. Organizer processing
6. KCC conversion (only when requested and checks pass)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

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
from .kcc_config import ConfigError, ConversionConfig, load_config
from .kcc_engine import KCCEngine
from .organizer import ConvertOnlyRequest, MangaOrganizer, OrganizerConfig


@dataclass
class ConversionSettings:
    """Metadata and configuration collected for KCC conversion."""

    manga_name: str
    author: str
    config: ConversionConfig
    engine: Optional[KCCEngine] = None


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
            "  [WARNING] This field cannot be empty or contain only "
            "invalid characters.",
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
            "  [WARNING] This field cannot be empty or contain only "
            "invalid characters.",
            "yellow",
        )


def _load_and_validate_config() -> Optional[ConversionConfig]:
    """Load the INI configuration and print clear errors when invalid."""
    try:
        return load_config()
    except ConfigError as exc:
        say()
        write_warning("Invalid conversion configuration; conversion blocked:")
        for issue in exc.issues:
            say(f"  - {issue}")
        say(
            "  Fix 'config-manga-conversion.ini' and run again."
        )
        return None


def _collect_conversion_settings(
    root_folder: str,
) -> Optional[ConversionSettings]:
    """Run config, dependency and capability checks before prompting."""
    config = _load_and_validate_config()
    if config is None:
        return None

    missing = missing_dependencies(config.output_format)
    if missing:
        say()
        write_warning("Conversion skipped. Missing dependency(ies):")
        for item in missing:
            say(f"  - {item}")
        return None

    engine = KCCEngine()
    capabilities = engine.capabilities()
    issues = engine.check_compatibility(config)
    if issues:
        say()
        write_warning(
            "Conversion blocked: the KCC found does not support all active "
            "options or is older than the minimum version (13.0.4)."
        )
        say(f"  KCC found: {capabilities.executable or 'unknown'} "
            f"(version {capabilities.version or 'unknown'})")
        for issue in issues:
            say(f"  - {issue.message()}")
        say("  Update KCC to 13.0.4 or newer or adjust the .ini file.")
        return None

    config_name = (
        config.source_path.name if config.source_path is not None else "config"
    )
    print_color(
        f"Configuration: {config_name} — profile {config.device_profile}, "
        f"format {config.output_format}",
        "cyan",
    )
    say("Active options:")
    for line in config.describe_active():
        say(f"  - {line}")
    for warning in config.warnings():
        write_warning(warning)

    print_color("Dependencies OK. Collecting conversion metadata...", "green")
    say()

    default_name = os.path.basename(os.path.normpath(root_folder)) or root_folder
    manga_name = _prompt_with_default("Manga name", default_name)
    author = _prompt_required("Author name")
    say()

    return ConversionSettings(
        manga_name=manga_name,
        author=author,
        config=config,
        engine=engine,
    )


def _configure_conversion(root_folder: str) -> Optional[ConversionSettings]:
    """Ask whether to convert and collect validated settings."""
    say()
    print_color("=== Conversion Options ===", "cyan")
    say("Generating output files requires:")
    say("  - KCC CLI v13.0.4+ (kcc-c2e)  -> tools/kcc/kcc-c2e.exe or KCC_C2E_PATH")
    say("  - KindleGen                  -> PATH or KINDLEGEN_PATH (for MOBI)")
    say("  - config-manga-conversion.ini in the project root")
    say()
    print_color(
        "Configuration, dependencies and KCC compatibility are checked before "
        "collecting the conversion metadata.",
        "yellow",
    )
    say()

    answer = read_input("Generate output files after processing? (Y/N)").strip()

    if answer.lower() == "/reset":
        request_restart()

    if not is_yes(answer):
        return None

    settings = _collect_conversion_settings(root_folder)
    if settings is None:
        print_color(
            "Continuing with organization only. Fix the issue and run again "
            "to generate the output files.",
            "yellow",
        )
        return None

    print_color("Output files will be generated after processing.", "green")
    return settings


def _convert_volumes(
    root_folder: str,
    volume_paths: List[Path],
    settings: ConversionSettings,
) -> None:
    """Run the KCC converter over the given volume folders."""
    output_dir = Path(root_folder) / OUTPUT_FOLDER_NAME

    converter = MobiConverter(settings.config, settings.engine)
    converter.convert(
        volume_paths=volume_paths,
        output_dir=output_dir,
        manga_name=settings.manga_name,
        author=settings.author,
    )


def _run_conversion(config: OrganizerConfig, settings: ConversionSettings) -> None:
    """Convert only the volumes that were processed in this run."""
    volume_numbers = config.processed_volume_numbers
    if not volume_numbers:
        write_warning("No processed volumes were found; conversion skipped.")
        return

    root = Path(config.root_folder)
    volume_paths = [
        root / config.volume_folder_name(volume) for volume in volume_numbers
    ]
    _convert_volumes(config.root_folder, volume_paths, settings)


def _run_convert_only(root_folder: str, volume_paths: List[Path]) -> None:
    """Handle the /convert command: convert existing volumes, no organization."""
    say()
    print_color("=== Direct Conversion ===", "cyan")
    print_color(
        "Volume configuration and chapter organization skipped.", "yellow"
    )
    say()
    print_color("Volumes selected for conversion:", "cyan")
    for volume_path in volume_paths:
        say(f"  - {volume_path.name}")

    settings = _collect_conversion_settings(root_folder)
    if settings is None:
        print_color(
            "Conversion cancelled. Fix the issue above and run again.",
            "yellow",
        )
        pause()
        return

    _convert_volumes(root_folder, volume_paths, settings)

    say()
    print_color("=== All Done ===", "cyan")
    print_color(f"Manga folder: {root_folder}", "green")
    print_color(f"Output folder: {Path(root_folder) / OUTPUT_FOLDER_NAME}", "green")
    pause()


def run_once() -> None:
    """Execute one complete organizer + optional converter session."""
    organizer = MangaOrganizer()

    try:
        config = organizer.configure()
    except ConvertOnlyRequest as request:
        _run_convert_only(
            request.root_folder,
            [Path(path) for path in request.volume_paths],
        )
        return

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
            f"Output folder: {Path(config.root_folder) / OUTPUT_FOLDER_NAME}",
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
