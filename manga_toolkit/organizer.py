"""Core manga organizer.

This is the original ProjectClone flow, refactored into a class so the unified
application can insert the optional MOBI step between the delete prompt and the
final processing confirmation.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import stat
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .console import (
    RestartProcess,
    fail,
    is_yes,
    print_color,
    read_input,
    request_restart,
    say,
    write_error,
    write_warning,
)

# ---------------------------------------------------------------------------
# Regular expressions (mirror the ones used by the original scripts)
# ---------------------------------------------------------------------------
CHAPTER_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
CONTAINS_DIGIT_RE = re.compile(r"\d")
IMAGE_EXTENSION_RE = re.compile(r"^\.(png|jpe?g|webp|gif|bmp)$", re.IGNORECASE)
DRIVE_ROOT_RE = re.compile(r"[A-Za-z]:")
VOLUME_FOLDER_RE = re.compile(r"^Volume(?:\s+(\d+))?$", re.IGNORECASE)
VOLUME_RANGE_RE = re.compile(r"^(\d+)-(\d+)$")
MAX_VOLUME_RANGE_SPAN = 10000


# ---------------------------------------------------------------------------
# Value conversion helpers
# ---------------------------------------------------------------------------
def ps_to_double(text: str) -> float:
    """Parse a chapter number, accepting both dot and comma decimals.

    ``129.5``, ``129,5`` and ``1,000.5`` are all accepted. When both
    separators are present, the comma is treated as a thousands separator.
    """
    text = text.strip()
    if text == "":
        return 0.0
    if "," in text and "." in text:
        text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    return float(text)


def ps_to_int(text: str) -> int:
    """Parse a strict integer (used for volume numbers).

    Rejects empty values, decimals and thousand separators instead of
    silently rounding them.
    """
    text = text.strip()
    if not re.fullmatch(r"[+-]?\d+", text):
        raise ValueError("not an integer")
    value = int(text)
    if not (-2147483648 <= value <= 2147483647):
        raise ValueError("value out of Int32 range")
    return value


def fmt_num(value: float | int) -> str:
    """Format numbers the way PowerShell displays int/double values."""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


def chapter_number(folder_name: str) -> Optional[float]:
    """First number found in a folder name (supports decimals like 129.5)."""
    match = CHAPTER_NUMBER_RE.search(folder_name)
    if not match:
        return None
    return float(match.group(0))


def chapter_sort_key(folder_path: str) -> float:
    number = chapter_number(os.path.basename(folder_path))
    return number if number is not None else 0.0


def _chapter_exists(number: float, chapter_folders: List[str]) -> bool:
    """Return True when an existing chapter folder matches the number."""
    for folder in chapter_folders:
        value = chapter_number(os.path.basename(folder))
        if value is not None and math.isclose(
            value, number, rel_tol=0.0, abs_tol=1e-9
        ):
            return True
    return False


def scan_volume_folders(
    root_folder: str, warnings: Optional[List[str]] = None
) -> Dict[int, str]:
    """Return the existing Volume folders as ``{number: path}``.

    Only folders named ``Volume`` (stored under key ``0``) or ``Volume X``
    are considered, matching the folders created by the organizer. When two
    folders map to the same number (e.g. ``Volume 7`` and ``Volume 007`` or
    ``Volume`` and ``Volume 0``), the exact name is preferred and a warning
    is appended to ``warnings`` when provided.
    """
    candidates: Dict[int, List[Tuple[str, str]]] = {}
    try:
        with os.scandir(root_folder) as entries:
            for entry in sorted(entries, key=lambda item: item.name.lower()):
                try:
                    if not entry.is_dir():
                        continue
                except OSError:
                    continue

                match = VOLUME_FOLDER_RE.match(entry.name)
                if not match:
                    continue

                number = int(match.group(1)) if match.group(1) else 0
                candidates.setdefault(number, []).append((entry.name, entry.path))
    except OSError:
        return {}

    volumes: Dict[int, str] = {}
    for number in sorted(candidates):
        options = candidates[number]
        exact = "Volume" if number == 0 else f"Volume {number}"
        preferred = next(
            (path for name, path in options if name.lower() == exact.lower()),
            options[0][1],
        )
        volumes[number] = preferred

        if len(options) > 1 and warnings is not None:
            ignored = [
                name for name, path in options if path != preferred
            ]
            warnings.append(
                f"Ambiguous volume folders for number {number}: using "
                f"'{os.path.basename(preferred)}'; ignoring {', '.join(ignored)}."
            )

    return volumes


def parse_volume_selection(text: str) -> Tuple[List[int], List[str]]:
    """Parse a volume selection like ``1 3 5`` or ``1-5``.

    Returns the sorted volume numbers and a list of validation errors.
    ``Volume`` (or ``0``) refers to the bare ``Volume`` folder, and tokens
    like ``Volume 3`` are accepted as volume 3.
    """
    normalized = re.sub(r"\s*-\s*", "-", text.strip())
    normalized = re.sub(
        r"(?i)\bvolume\s+(\d+)\b", r"\1", normalized
    )
    tokens = [token for token in re.split(r"[\s,]+", normalized) if token]

    numbers: set[int] = set()
    errors: List[str] = []

    if not tokens:
        errors.append("Enter at least one volume number (or press Enter for all).")
        return [], errors

    for token in tokens:
        if token.lower() == "volume":
            numbers.add(0)
            continue

        range_match = VOLUME_RANGE_RE.match(token)
        if range_match:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start > end:
                errors.append(
                    f"Invalid range '{token}': start must be less than or equal to end."
                )
            elif end - start > MAX_VOLUME_RANGE_SPAN:
                errors.append(
                    f"Range '{token}' is too large (maximum {MAX_VOLUME_RANGE_SPAN} volumes)."
                )
            else:
                numbers.update(range(start, end + 1))
            continue

        if token.isdigit():
            numbers.add(int(token))
            continue

        errors.append(f"Invalid volume '{token}'.")

    return sorted(numbers), errors


def image_sort_key(base_name: str) -> int:
    """Sort key used by the original script: all digits of the base name."""
    digits = re.sub(r"[^\d]", "", base_name)
    if digits == "":
        return 0
    try:
        return int(digits)
    except ValueError:
        return 0


def _remove_readonly(func, path, _exc_info) -> None:
    """Make read-only files writable before retrying (Remove-Item -Force)."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _files_identical(path_a: str, path_b: str) -> bool:
    """Return True when two files have the same size and bytes."""
    try:
        if os.path.getsize(path_a) != os.path.getsize(path_b):
            return False
        with open(path_a, "rb") as file_a, open(path_b, "rb") as file_b:
            while True:
                chunk_a = file_a.read(1024 * 1024)
                chunk_b = file_b.read(1024 * 1024)
                if chunk_a != chunk_b:
                    return False
                if not chunk_a:
                    return True
    except OSError:
        return False


@dataclass
class ChapterMigration:
    """Result of migrating one chapter folder into a volume."""

    next_image_number: int
    complete: bool
    leftovers: List[str]


def process_chapter_images(
    chapter_folder: str,
    volume_folder: str,
    start_image_number: int,
    move_mode: bool,
) -> ChapterMigration:
    """Copy or move every image (including nested ones) into the volume folder.

    The migration is only considered complete when no files remain in the
    chapter folder after a move. Destination collisions with identical files
    are safe to remove in move mode; collisions with different content keep the
    source file so no data is lost.
    """
    chapter_name = os.path.basename(chapter_folder)

    files: List[Tuple[str, str, str, str]] = []
    try:
        for current_root, _dirs, filenames in os.walk(chapter_folder):
            for filename in filenames:
                base_name, extension = os.path.splitext(filename)
                if not IMAGE_EXTENSION_RE.match(extension):
                    continue
                source = os.path.join(current_root, filename)
                relative = os.path.relpath(source, chapter_folder)
                files.append((source, base_name, extension, relative))
    except OSError:
        files = []

    files.sort(key=lambda item: (image_sort_key(item[1]), item[3].lower()))

    if not files:
        write_warning(f"No image files found in folder {chapter_name}. Skipping.")

    counter = start_image_number
    leftovers: List[str] = []

    for source, _base_name, extension, relative in files:
        new_name = f"{counter:03d}{extension}"
        destination = os.path.join(volume_folder, new_name)

        if os.path.exists(destination):
            if _files_identical(source, destination):
                if move_mode:
                    try:
                        os.remove(source)
                    except OSError as exc:
                        write_warning(
                            f"Cannot remove duplicate source file '{relative}': {exc}"
                        )
                        leftovers.append(relative)
                counter += 1
                continue

            write_warning(
                f"File already exists with different content at destination: "
                f"{new_name}. Keeping source file '{relative}'."
            )
            leftovers.append(relative)
            counter += 1
            continue

        try:
            if move_mode:
                shutil.move(source, destination)
            else:
                shutil.copy2(source, destination)
        except OSError as exc:
            action = "move" if move_mode else "copy"
            write_warning(
                f"Cannot {action} file '{source}' to '{destination}': {exc}. "
                "Keeping source file."
            )
            leftovers.append(relative)
        counter += 1

    complete = True
    if move_mode:
        remaining: List[str] = []
        for current_root, _dirs, filenames in os.walk(chapter_folder):
            for filename in filenames:
                remaining.append(
                    os.path.relpath(
                        os.path.join(current_root, filename), chapter_folder
                    )
                )
        if remaining:
            complete = False
            leftovers.extend(remaining)

    return ChapterMigration(
        next_image_number=counter,
        complete=complete,
        leftovers=sorted(set(leftovers)),
    )


# ---------------------------------------------------------------------------
# Configuration result
# ---------------------------------------------------------------------------
@dataclass
class OrganizerConfig:
    """Everything the organizer needs to run after configuration."""

    root_folder: str
    first_volume: int
    total_volumes: int
    first_start_chapter: float
    chapter_folders: List[str]
    last_chapter_num: float
    volume_ranges: Dict[int, Optional[Tuple[float, float]]] = field(default_factory=dict)
    should_move: bool = False
    single_volume: bool = False

    @property
    def processed_volume_numbers(self) -> List[int]:
        """Volume numbers that were configured and are not marked as skipped."""
        return [
            volume
            for volume in sorted(self.volume_ranges)
            if self.volume_ranges[volume] is not None
        ]

    def volume_folder_name(self, volume: int) -> str:
        """Folder name for a volume.

        In single volume mode there is no volume number, so the folder is just
        ``Volume``. Otherwise it is ``Volume X``.
        """
        if self.single_volume:
            return "Volume"
        return f"Volume {volume}"


class ConvertOnlyRequest(Exception):
    """Signals that the user requested direct conversion with ``/convert``."""

    def __init__(self, root_folder: str, volume_paths: List[str]) -> None:
        super().__init__("Direct MOBI conversion requested")
        self.root_folder = root_folder
        self.volume_paths = volume_paths


# ---------------------------------------------------------------------------
# Organizer
# ---------------------------------------------------------------------------
class MangaOrganizer:
    """Interactive core flow that turns chapter folders into volume folders."""

    def configure(self) -> OrganizerConfig:
        """Run the configuration prompts and return the resulting config."""
        print_color("=== Manga Volume Organizer ===", "cyan")

        say()
        print_color("=== Available Commands ===", "cyan")
        say()
        print_color("Commands available during volume configuration:", "white")
        say("  /help    - Show this help message")
        say("  /reset   - Restart the entire process")
        say("  /reset-cap - Go back to previous volume")
        say("  /convert - Convert existing Volume folders directly (volume prompt only)")
        say()

        root_folder = read_input(
            "Enter the root folder path of your manga "
            "(e.g., C:\\Users\\User\\Documents\\Manga Directory)"
        )
        root_folder = root_folder.strip()

        if root_folder.lower() == "/reset":
            request_restart()

        if root_folder.lower() == "/help":
            self.show_help()
            raise RestartProcess()

        if not os.path.exists(root_folder):
            fail(f"The specified folder does not exist: {root_folder}")

        root_folder = os.path.abspath(root_folder)
        root_folder = root_folder.rstrip("\\")
        if DRIVE_ROOT_RE.fullmatch(root_folder):
            root_folder += "\\"

        print_color(f"Root folder set to: {root_folder}", "green")

        # ------------------------------------------------------------------
        # Volume range
        # ------------------------------------------------------------------
        volumes_input = read_input(
            "Enter number of volumes, or volume range (e.g., 3 or 2 7). "
            "Use 0 for a single volume, or /convert to convert existing volumes"
        )
        volumes_input = volumes_input.strip()

        if volumes_input.lower() == "/reset":
            request_restart()

        if volumes_input.lower() == "/help":
            self.show_help()
            raise RestartProcess()

        if volumes_input.lower() == "/convert":
            volume_paths = self.ask_convert_volumes(root_folder)
            raise ConvertOnlyRequest(root_folder, volume_paths)

        parts = re.split(r"\s+", volumes_input)
        single_volume = False
        ask_start_chapter = False

        if len(parts) == 1:
            try:
                requested_volumes = ps_to_int(parts[0])
            except (ValueError, OverflowError):
                fail("Invalid format. Enter a valid number.")

            if requested_volumes < 0:
                fail(
                    "Number of volumes cannot be negative. "
                    "Use 0 for a single volume."
                )

            if requested_volumes == 0:
                # A single volume has no volume number: the MOBI title and
                # filename are just the manga name.
                single_volume = True
                ask_start_chapter = True
                first_volume = 1
                total_volumes = 1
                print_color(
                    "Single volume mode: no volume number will be added to the "
                    "MOBI title.",
                    "green",
                )
            else:
                first_volume = 1
                total_volumes = requested_volumes
        elif len(parts) == 2:
            try:
                first_volume = ps_to_int(parts[0])
                total_volumes = ps_to_int(parts[1])
            except (ValueError, OverflowError):
                fail("Invalid format. Enter valid numbers (e.g., 4 8)")

            if first_volume < 1 or total_volumes < 1:
                fail(
                    "Volume numbers must be at least 1. "
                    "Use 0 alone for a single volume."
                )

            if first_volume > total_volumes:
                fail("First volume must be less than or equal to last volume.")

            if first_volume == total_volumes:
                # Repeated number (e.g., "9 9") means only that volume is
                # generated, asking for its start and end chapter.
                ask_start_chapter = True
                print_color(
                    f"Single volume mode: only Volume {fmt_num(first_volume)} "
                    "will be generated.",
                    "green",
                )
        else:
            fail(
                "Invalid format. Enter one number e.g., 18 or two numbers "
                "separated by space (e.g., 4 8)"
            )

        if single_volume:
            print_color("Working with a single volume.", "green")
        else:
            print_color(
                f"Working with volumes {fmt_num(first_volume)} to {fmt_num(total_volumes)}",
                "green",
            )

        # ------------------------------------------------------------------
        # Starting chapter (needed when the first volume is not 1 or when
        # configuring a single volume)
        # ------------------------------------------------------------------
        first_start_chapter = 1.0
        use_all_chapters = False
        if first_volume == 1 and not ask_start_chapter:
            first_start_chapter = 1.0
        else:
            start_chapter_prompt = (
                "Enter the starting chapter number (press Enter for all available chapters)"
                if single_volume
                else (
                    f"Enter the starting chapter number for Volume "
                    f"{fmt_num(first_volume)} (default: 1)"
                )
            )
            start_chapter_input = read_input(start_chapter_prompt)
            start_chapter_input = start_chapter_input.strip()

            if start_chapter_input.lower() == "/reset":
                request_restart()

            if start_chapter_input.lower() == "/help":
                self.show_help()
                raise RestartProcess()

            if start_chapter_input != "":
                try:
                    first_start_chapter = ps_to_double(start_chapter_input)
                    if first_start_chapter < 0:
                        fail("Starting chapter cannot be negative.")
                except (ValueError, OverflowError):
                    fail("Invalid format. Enter a valid chapter number (e.g., 5 or 129.5).")
            elif single_volume:
                # Empty start in single volume mode means: use every available
                # chapter, from the first to the last one found.
                use_all_chapters = True

        # ------------------------------------------------------------------
        # Collect chapter folders
        # ------------------------------------------------------------------
        chapter_folders: List[str] = []
        try:
            with os.scandir(root_folder) as entries:
                for entry in entries:
                    try:
                        if (
                            entry.is_dir()
                            and CONTAINS_DIGIT_RE.search(entry.name)
                            and not VOLUME_FOLDER_RE.match(entry.name)
                        ):
                            chapter_folders.append(os.path.join(root_folder, entry.name))
                    except OSError:
                        continue
        except OSError:
            chapter_folders = []

        chapter_folders.sort(key=chapter_sort_key)

        if len(chapter_folders) == 0:
            write_warning(
                "No chapter folders found in root. Check folder names "
                "(e.g., 'Chapter 1')."
            )
            raise SystemExit(0)

        print_color(f"Found {len(chapter_folders)} chapter folder(s).", "yellow")

        last_chapter_num = 0.0
        if chapter_folders:
            last_match = CHAPTER_NUMBER_RE.search(os.path.basename(chapter_folders[-1]))
            if last_match:
                last_chapter_num = float(last_match.group(0))

        first_available_chapter = 1.0
        if chapter_folders:
            first_num = chapter_number(os.path.basename(chapter_folders[0]))
            if first_num is not None:
                first_available_chapter = first_num

        # Volume 1 normally starts at chapter 1, but if the collection has a
        # chapter 0 (prologue) it must be included automatically.
        if (
            first_volume == 1
            and not ask_start_chapter
            and first_available_chapter < 1
        ):
            first_start_chapter = first_available_chapter

        if use_all_chapters:
            print_color(
                f"Using all available chapters: Cap {fmt_num(first_available_chapter)} "
                f"to Cap {fmt_num(last_chapter_num)}.",
                "green",
            )

        # ------------------------------------------------------------------
        # End chapter for each volume
        # ------------------------------------------------------------------
        volume_ranges: Dict[int, Optional[Tuple[float, float]]] = {}
        prev_end_chapter = 0.0
        current_vol = first_volume

        while current_vol <= total_volumes:
            if current_vol == first_volume:
                start_chapter = first_start_chapter
            else:
                start_chapter = int(math.floor(prev_end_chapter)) + 1

            if start_chapter > last_chapter_num and last_chapter_num > 0:
                print_color(
                    f"All chapters have been assigned. Skipping volume {fmt_num(current_vol)}.",
                    "yellow",
                )
                volume_ranges[current_vol] = None
                current_vol += 1
                continue

            while True:
                if use_all_chapters:
                    volume_ranges[current_vol] = (
                        first_available_chapter,
                        last_chapter_num,
                    )
                    print_color(
                        f"   Chapter range: Cap {fmt_num(first_available_chapter)} "
                        f"to Cap {fmt_num(last_chapter_num)}",
                        "cyan",
                    )
                    prev_end_chapter = last_chapter_num
                    use_all_chapters = False
                    current_vol += 1
                    break

                expected_end_display = f"Cap {fmt_num(start_chapter)} - Cap ?"

                if single_volume:
                    volume_prompt = "Single volume"
                else:
                    volume_prompt = f"Volume {fmt_num(current_vol)}"

                end_input = read_input(
                    f"{volume_prompt} - Enter the END chapter number "
                    f"({expected_end_display}; or START END to override)"
                )
                end_input = end_input.strip()

                if end_input.lower() == "/reset":
                    request_restart()

                if end_input.lower() == "/help":
                    self.show_help(include_reset_cap_note=False)
                    continue

                if end_input.lower() == "/reset-cap":
                    if current_vol <= first_volume:
                        print_color("Already at first volume. Cannot go back further.", "yellow")
                        continue

                    print_color("Going back to previous volume...", "yellow")
                    remove_vol = current_vol - 1
                    if remove_vol in volume_ranges:
                        removed_range = volume_ranges[remove_vol]
                        if removed_range is not None:
                            prev_vol = remove_vol - 1
                            if prev_vol in volume_ranges:
                                prev_range = volume_ranges[prev_vol]
                                if prev_range is not None:
                                    prev_end_chapter = prev_range[1]
                            else:
                                prev_end_chapter = removed_range[0] - 1
                        del volume_ranges[remove_vol]
                    current_vol = remove_vol
                    if current_vol == first_volume:
                        start_chapter = first_start_chapter
                    else:
                        start_chapter = int(math.floor(prev_end_chapter)) + 1
                    expected_end_display = f"Cap {fmt_num(start_chapter)} - Cap ?"
                    continue

                valid = False
                tokens = end_input.split()

                if len(tokens) == 2:
                    try:
                        custom_start = ps_to_double(tokens[0])
                        end_ch = ps_to_double(tokens[1])
                    except (ValueError, OverflowError):
                        write_error(
                            "Invalid format. Enter an END chapter (e.g., 41) "
                            "or START END to override (e.g., 31.6 41)."
                        )
                    else:
                        if custom_start < 0 or end_ch < 0:
                            write_error("Chapter numbers cannot be negative.")
                        elif end_ch < custom_start:
                            write_error(
                                f"End chapter must be at least "
                                f"{fmt_num(custom_start)} "
                                "(start of this volume)."
                            )
                        else:
                            missing_numbers = [
                                number
                                for number in (custom_start, end_ch)
                                if not _chapter_exists(number, chapter_folders)
                            ]
                            if missing_numbers:
                                missing_text = ", ".join(
                                    fmt_num(number)
                                    for number in missing_numbers
                                )
                                write_error(
                                    f"Chapter(s) {missing_text} not found in "
                                    "the chapter folders. Enter existing "
                                    "chapter numbers."
                                )
                            else:
                                overlapping = None
                                for other_vol, other_range in volume_ranges.items():
                                    if other_range is None:
                                        continue
                                    other_start, other_end = other_range
                                    if (
                                        custom_start <= other_end
                                        and end_ch >= other_start
                                    ):
                                        overlapping = (
                                            other_vol,
                                            other_start,
                                            other_end,
                                        )
                                        break
                                if overlapping is not None:
                                    other_vol, other_start, other_end = overlapping
                                    write_error(
                                        f"Chapters {fmt_num(custom_start)} to "
                                        f"{fmt_num(end_ch)} overlap Volume "
                                        f"{fmt_num(other_vol)} (Cap "
                                        f"{fmt_num(other_start)} to Cap "
                                        f"{fmt_num(other_end)}). "
                                        "Chapters already selected cannot be "
                                        "used again."
                                    )
                                else:
                                    start_chapter = custom_start
                                    valid = True
                else:
                    try:
                        end_ch = ps_to_double(end_input)
                        if current_vol == first_volume:
                            if end_ch >= start_chapter:
                                valid = True
                            else:
                                write_error(
                                    f"End chapter must be at least {fmt_num(start_chapter)} "
                                    "(start of this volume)."
                                )
                        else:
                            if end_ch > prev_end_chapter:
                                valid = True
                            else:
                                write_error(
                                    f"End chapter must be greater than {fmt_num(prev_end_chapter)} "
                                    "(end of previous volume)."
                                )
                    except (ValueError, OverflowError):
                        write_error(
                            "Invalid format. Enter a valid chapter number (e.g., 10 or 129.5)."
                        )

                if valid:
                    if end_ch > last_chapter_num and last_chapter_num > 0:
                        print_color(
                            f"   Note: Requested end chapter {fmt_num(end_ch)} exceeds available "
                            f"chapters. Capping to {fmt_num(last_chapter_num)}.",
                            "yellow",
                        )
                        end_ch = last_chapter_num
                    if start_chapter > end_ch:
                        print_color(
                            f"   Skipping volume {fmt_num(current_vol)} - "
                            "no chapters in this range.",
                            "yellow",
                        )
                        volume_ranges[current_vol] = None
                        prev_end_chapter = end_ch
                    else:
                        volume_ranges[current_vol] = (start_chapter, end_ch)
                        print_color(
                            f"   Chapter range: Cap {fmt_num(start_chapter)} "
                            f"to Cap {fmt_num(end_ch)}",
                            "cyan",
                        )
                        prev_end_chapter = end_ch
                    current_vol += 1
                    break

        # ------------------------------------------------------------------
        # Summary
        # ------------------------------------------------------------------
        say()
        print_color("=== Configuration Summary ===", "cyan")
        say()
        print_color(
            f"{'Volume':<10} {'Start Chapter':<15} {'End Chapter':<15}",
            "white",
        )
        print_color(
            f"{'------':<10} {'-------------':<15} {'---------':<15}",
            "darkgray",
        )

        for vol in sorted(volume_ranges):
            volume_range = volume_ranges[vol]
            volume_display = "Single" if single_volume else fmt_num(vol)
            if volume_range is not None:
                print_color(
                    f"{volume_display:<10} {fmt_num(volume_range[0]):<15} "
                    f"{fmt_num(volume_range[1]):<15}",
                    "green",
                )
            else:
                print_color(
                    f"{volume_display:<10} {'Skipped':<15} {'Skipped':<15}",
                    "darkgray",
                )

        say()
        print_color(f"Total chapters available: {fmt_num(last_chapter_num)}", "yellow")
        say()

        return OrganizerConfig(
            root_folder=root_folder,
            first_volume=first_volume,
            total_volumes=total_volumes,
            first_start_chapter=first_start_chapter,
            chapter_folders=chapter_folders,
            last_chapter_num=last_chapter_num,
            volume_ranges=volume_ranges,
            single_volume=single_volume,
        )

    def ask_convert_volumes(self, root_folder: str) -> List[str]:
        """Ask which existing Volume folders should be converted.

        Used by the ``/convert`` command. Pressing Enter selects every volume.
        Missing volumes are reported and the user is asked again.
        """
        scan_warnings: List[str] = []
        available = scan_volume_folders(root_folder, scan_warnings)
        for warning in scan_warnings:
            write_warning(warning)

        if not available:
            write_warning(
                "No Volume folders found in root. Expected folders like "
                "'Volume', 'Volume 1', 'Volume 2'."
            )
            request_restart()
            raise AssertionError("unreachable")

        say()
        print_color("=== Direct MOBI Conversion ===", "cyan")
        say("Available Volume folders:")
        for number, path in available.items():
            label = "Volume" if number == 0 else f"Volume {number}"
            say(f"  [{number}] {label}")

        say()
        while True:
            selection = read_input(
                "Volumes to convert (e.g., 1 3 5 or 1-5; 0 = Volume; "
                "press Enter for all)"
            ).strip()

            if selection.lower() == "/reset":
                request_restart()

            if selection == "":
                return [available[number] for number in available]

            numbers, errors = parse_volume_selection(selection)
            for error in errors:
                write_warning(error)
            if errors:
                continue

            missing = [number for number in numbers if number not in available]
            if missing:
                labels = ", ".join(
                    "Volume" if number == 0 else f"Volume {number}"
                    for number in missing
                )
                write_warning(
                    f"Volume(s) not found: {labels}. Please enter the volumes again."
                )
                continue

            return [available[number] for number in numbers]

    def ask_delete_mode(self, config: OrganizerConfig) -> bool:
        """Ask whether processed chapter folders should be removed."""
        delete_mode = read_input("Delete old chapter folders after organization? (Y/N)")
        delete_mode = delete_mode.strip()

        if delete_mode.lower() == "/reset":
            request_restart()

        config.should_move = is_yes(delete_mode)
        return config.should_move

    def confirm_start(self, config: OrganizerConfig) -> None:
        """Ask for the final confirmation. Raises RestartProcess when cancelled."""
        say()
        print_color("=== Confirm Process ===", "cyan")
        if config.should_move:
            print_color("Mode: MOVE images (original folders will be deleted)", "yellow")
        else:
            print_color("Mode: COPY images (original folders will be kept)", "green")

        confirm_process = read_input("Start processing? (Y/N)")
        confirm_process = confirm_process.strip()

        if confirm_process.lower() == "/reset":
            request_restart()

        if not is_yes(confirm_process):
            print_color("Process cancelled. Starting over...", "yellow")
            raise RestartProcess()

    def process(self, config: OrganizerConfig) -> None:
        """Create the volume folders and move/copy every configured chapter."""
        # Create all volume folders upfront.
        volume_dir_paths: set[str] = set()
        for vol, volume_range in config.volume_ranges.items():
            if volume_range is not None:
                volume_dir = os.path.join(
                    config.root_folder, config.volume_folder_name(vol)
                )
                volume_dir_paths.add(
                    os.path.normcase(os.path.abspath(volume_dir))
                )
                if os.path.exists(volume_dir) and not os.path.isdir(volume_dir):
                    fail(
                        f"Cannot use '{volume_dir}' as a volume folder: a file "
                        "with that name already exists. Rename or remove it and "
                        "run again."
                    )
                if not os.path.exists(volume_dir):
                    try:
                        os.makedirs(volume_dir)
                    except OSError as exc:
                        fail(f"Cannot create directory '{volume_dir}': {exc}")

        migrations: Dict[str, ChapterMigration] = {}

        # Process each volume and its chapters.
        for vol, volume_range in config.volume_ranges.items():
            if volume_range is None:
                continue

            start_chapter, end_chapter = volume_range
            volume_dir = os.path.join(
                config.root_folder, config.volume_folder_name(vol)
            )
            volume_label = (
                "Single volume" if config.single_volume else f"Volume {fmt_num(vol)}"
            )
            print_color(
                f"Processing {volume_label} "
                f"(chapters {fmt_num(start_chapter)} to {fmt_num(end_chapter)})",
                "cyan",
            )

            image_counter = 1
            for cap in config.chapter_folders:
                chapter_num = chapter_number(os.path.basename(cap))
                if chapter_num is None:
                    continue

                if not (start_chapter <= chapter_num <= end_chapter):
                    continue

                cap_key = os.path.normcase(os.path.abspath(cap))
                if cap_key in volume_dir_paths:
                    write_warning(
                        f"Skipping '{os.path.basename(cap)}': it is a volume "
                        "folder, not a chapter folder."
                    )
                    continue
                if cap_key in migrations:
                    continue

                migration = process_chapter_images(
                    cap, volume_dir, image_counter, config.should_move
                )
                migrations[cap_key] = migration
                image_counter = migration.next_image_number

            print_color(
                f"  -> {volume_label} complete "
                f"({image_counter - 1} image(s))",
                "green",
            )

        # Optionally delete only chapter folders whose contents were fully
        # migrated. Any leftover file keeps the whole chapter folder intact.
        if config.should_move:
            removed = 0
            for cap in config.chapter_folders:
                cap_key = os.path.normcase(os.path.abspath(cap))
                if cap_key in volume_dir_paths:
                    continue
                migration = migrations.get(cap_key)
                if migration is None:
                    continue
                if not migration.complete:
                    leftovers = ", ".join(migration.leftovers) or "unknown files"
                    write_warning(
                        f"Keeping chapter folder '{os.path.basename(cap)}' because "
                        f"not all files were migrated: {leftovers}."
                    )
                    continue

                try:
                    shutil.rmtree(cap, onerror=_remove_readonly)
                    removed += 1
                except OSError as exc:
                    fail(f"Cannot remove item '{cap}': {exc}")
            print_color(
                f"Removed {removed} processed chapter folder(s).",
                "green",
            )
        else:
            print_color("Old chapter folders kept. Original structure preserved.", "green")

        say()
        print_color("=== Organization Complete ===", "cyan")
        print_color(f"Volume folders created/updated in: {config.root_folder}", "green")
        print_color(
            "Each volume folder (e.g., 'Volume X') now contains all images directly "
            "(no subchapter folders).",
            "yellow",
        )

    def show_help(self, include_reset_cap_note: bool = True) -> None:
        say()
        print_color("=== Manga Volume Organizer - Commands ===", "cyan")
        say()
        say("Volume Config: Enter number of volumes, or range (e.g., 3 or 4 8)")
        say("Single Volume: Enter 0 (no volume number in the MOBI title)")
        say("One Volume Only: Enter the same number twice (e.g., 9 9)")
        say("Volume Range: For range input, you'll be asked for starting chapter")
        say("Chapter Override: At a volume prompt, enter START END (e.g., 31.6 41) to override its start and end chapters")
        say("/convert      - Skip organization and convert existing Volume folders")
        say()
        say("/reset          - Restart the entire process")
        say("/help          - Show this help message")
        if include_reset_cap_note:
            say("/reset-cap     - Go back to previous volume (during volume configuration only)")
        else:
            say("/reset-cap     - Go back to previous volume")
        say()
        say("Delete: Y = Move (delete originals), N = Copy (keep originals)")
        say("Confirm: Y = Start processing, N = Cancel")
        say()
