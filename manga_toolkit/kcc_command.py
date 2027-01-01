"""Build KCC CLI arguments from the validated conversion configuration.

Every preset option has its own builder method so each adjustment can be
tested in isolation and contributes to the command deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from .kcc_config import ConversionConfig


@dataclass
class CompatibilityIssue:
    """An active option/version that the available KCC engine cannot honor."""

    option: str
    value: Any
    flag: str
    reason: str

    def message(self) -> str:
        return (
            f"option '{self.option}' = {self.value} -> flag '{self.flag}' "
            f"not supported: {self.reason}"
        )


@dataclass
class KCCCommand:
    """Generated command data for one volume."""

    args: List[str] = field(default_factory=list)
    skip_first: int = 0
    skip_last: int = 0
    profile: str = "KV"
    output_format: str = "MOBI"
    title: str = ""
    author: str = ""
    output_dir: Optional[Path] = None
    applied: List[str] = field(default_factory=list)
    incompatibilities: List[CompatibilityIssue] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return bool(self.incompatibilities)

    def context_args(self) -> List[str]:
        """Return context flags in the canonical order."""
        result: List[str] = ["-p", self.profile, "-f", self.output_format]
        if self.title:
            result.extend(["-t", self.title])
        if self.author:
            result.extend(["-a", self.author])
        return result

    def full_args(self) -> List[str]:
        """Return context flags followed by the preset option flags."""
        return [*self.context_args(), *self.args]


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


class KCCCommandBuilder:
    """Build a :class:`KCCCommand` using one method per configuration option."""

    def __init__(
        self,
        config: ConversionConfig,
        capabilities: Optional[Any] = None,
    ) -> None:
        self.config = config
        self.capabilities = capabilities
        self._args: List[str] = []
        self._applied: List[str] = []
        self._incompatibilities: List[CompatibilityIssue] = []
        self._title = ""
        self._author = ""
        self._output_dir: Optional[Path] = None
        self._profile = config.device_profile
        self._output_format = config.output_format
        self._skip_first = 0
        self._skip_last = 0

    @property
    def args(self) -> List[str]:
        """Current preset flags (read-only view used for diagnostics/tests)."""
        return self._args

    @property
    def incompatibilities(self) -> List[CompatibilityIssue]:
        """Current blocking compatibility issues."""
        return self._incompatibilities

    # ------------------------------------------------------------------
    # Capability / bookkeeping helpers
    # ------------------------------------------------------------------
    def _supports(self, flag: str) -> bool:
        if self.capabilities is None:
            return True
        supports = getattr(self.capabilities, "supports", None)
        if callable(supports):
            return bool(supports(flag))
        flags = getattr(self.capabilities, "supported_flags", set())
        return flag in flags

    def _incompatible(self, option: str, value: Any, flag: str, reason: str) -> None:
        self._incompatibilities.append(
            CompatibilityIssue(option=option, value=value, flag=flag, reason=reason)
        )

    def _flag(self, option: str, value: Any, flag: str) -> bool:
        """Add a boolean flag when supported; otherwise record incompatibility."""
        if not self._supports(flag):
            self._incompatible(
                option,
                value,
                flag,
                "not supported by the KCC found (minimum version 13.0.4)",
            )
            return False
        self._args.append(flag)
        self._applied.append(f"{option} = {value} -> {flag}")
        return True

    def _value_flag(
        self,
        option: str,
        value: Any,
        flag: str,
        emitted_value: str,
    ) -> bool:
        if not self._supports(flag):
            self._incompatible(
                option,
                value,
                flag,
                "not supported by the KCC found (minimum version 13.0.4)",
            )
            return False
        self._args.extend([flag, emitted_value])
        self._applied.append(f"{option} = {value} -> {flag} {emitted_value}")
        return True

    def _unavailable(self, option: str, value: Any, flag: str) -> None:
        """Unavailable preset options are never emitted."""
        self._incompatible(
            option,
            value,
            flag,
            "option unavailable in the preset; keep OFF",
        )

    # ------------------------------------------------------------------
    # Context setters
    # ------------------------------------------------------------------
    def set_profile(self, profile: Optional[str] = None) -> "KCCCommandBuilder":
        self._profile = profile if profile is not None else self.config.device_profile
        return self

    def set_output_format(
        self, output_format: Optional[str] = None
    ) -> "KCCCommandBuilder":
        self._output_format = (
            output_format if output_format is not None else self.config.output_format
        )
        return self

    def set_title(self, title: str) -> "KCCCommandBuilder":
        self._title = title
        return self

    def set_author(self, author: str) -> "KCCCommandBuilder":
        self._author = author
        return self

    def set_output_dir(self, output_dir: Optional[Path]) -> "KCCCommandBuilder":
        self._output_dir = Path(output_dir) if output_dir is not None else None
        return self

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------
    def apply_webtoon_mode(self) -> None:
        if self.config.webtoon_mode:
            self._flag("Webtoon mode", "ON", "-w")

    def apply_reading_direction(self) -> None:
        value = self.config.reading_direction
        if value == "Manga":
            self._flag("Reading direction", value, "-m")
        elif value in ("Left to right", "left to right"):
            return
        else:
            self._incompatible(
                "Reading direction",
                value,
                "-m",
                f"invalid Reading direction value: {value}",
            )

    def apply_zoom_into_half_pages(self) -> None:
        if self.config.zoom_into_half_pages:
            self._flag("Zoom into half pages", "ON", "-2")

    def apply_wide_pages(self) -> None:
        value = self.config.wide_pages
        mapping = {
            "Split": "0",
            "Rotate": "1",
            "Both": "2",
            "Halves + whole page": "2",
        }
        if value in mapping:
            self._value_flag("Wide pages", value, "-r", mapping[value])
        else:
            self._incompatible(
                "Wide pages", value, "-r", f"invalid Wide pages value: {value}"
            )

    def apply_line_up_two_page_scenes(self) -> None:
        if self.config.line_up_two_page_scenes:
            self._flag("Line up two-page scenes", "ON", "--spreadshift")

    def apply_turn_pages_other_way(self) -> None:
        if self.config.turn_pages_other_way:
            self._flag("Turn pages the other way", "ON", "--invertdirection")

    def apply_only_resize_pages(self) -> None:
        if self.config.only_resize_pages:
            self._flag("Only resize pages", "ON", "--lightnovel")

    def apply_keep_wide_pages_upright(self) -> None:
        if not self.config.keep_wide_pages_upright:
            return
        if self.config.wide_pages == "Rotate":
            self._incompatible(
                "Keep wide pages upright",
                "ON",
                "--norotate",
                "unavailable with Wide pages = Rotate",
            )
            return
        self._flag("Keep wide pages upright", "ON", "--norotate")

    def apply_rotate_wide_pages_clockwise(self) -> None:
        if not self.config.rotate_wide_pages_clockwise:
            return
        if self.config.keep_wide_pages_upright:
            self._incompatible(
                "Rotate wide pages clockwise",
                "ON",
                "--rotateright",
                "requires Keep wide pages upright = OFF",
            )
            return
        self._flag("Rotate wide pages clockwise", "ON", "--rotateright")

    def apply_stack_strips_two_by_two(self) -> None:
        if self.config.stack_strips_two_by_two:
            self._flag("Stack strips two by two", "ON", "--maximizestrips")

    def apply_basic_double_tap_zoom(self) -> None:
        if self.config.basic_double_tap_zoom:
            self._unavailable(
                "Basic double-tap zoom", "ON", "--legacypanelview"
            )

    def apply_zoom_down_one_side_first(self) -> None:
        if self.config.zoom_down_one_side_first:
            self._flag(
                "Zoom down one side first", "ON", "--vertical4panel"
            )

    # ------------------------------------------------------------------
    # Fit to screen
    # ------------------------------------------------------------------
    def apply_trim_empty_margins(self) -> None:
        value = self.config.trim_empty_margins
        mapping = {
            "Off": "0",
            "Margins only": "1",
            "+ page numbers": "2",
        }
        if value in mapping:
            self._value_flag("Trim empty margins", value, "-c", mapping[value])
        else:
            self._incompatible(
                "Trim empty margins",
                value,
                "-c",
                f"invalid Trim empty margins value: {value}",
            )

    def apply_keep_margin(self) -> None:
        value = self.config.keep_margin
        if value == 0:
            return
        if value < 0 or value > 100:
            self._incompatible(
                "Keep a margin (%)",
                value,
                "--preservemargin",
                "value must be between 0 and 100",
            )
            return
        self._value_flag("Keep a margin (%)", value, "--preservemargin", str(int(value)))

    def apply_edge_color(self) -> None:
        value = self.config.edge_color
        if value == "Auto":
            return
        if value == "White":
            self._flag("Edge color", value, "--whiteborders")
        elif value == "Black":
            self._flag("Edge color", value, "--blackborders")
        else:
            self._incompatible(
                "Edge color", value, "--whiteborders", f"invalid value: {value}"
            )

    def apply_trim_strength(self) -> None:
        value = float(self.config.trim_strength)
        # 0 means the KCC default strength (1.0); never pass ``--cp 0``.
        effective = 1.0 if value == 0 else value
        if effective == 1.0:
            return
        if effective < 0 or effective > 3:
            self._incompatible(
                "Trim strength", value, "--cp", "value must be between 0 and 3"
            )
            return
        self._value_flag(
            "Trim strength", value, "--cp", _format_number(effective)
        )

    def apply_trim_limit(self) -> None:
        value = float(self.config.trim_limit)
        if value == 0:
            return
        if value < 0 or value > 1:
            self._incompatible(
                "Trim limit", value, "--cm", "value must be between 0.0 and 1.0"
            )
            return
        self._value_flag("Trim limit", value, "--cm", _format_number(value))

    def apply_trim_panel_gaps(self) -> None:
        value = self.config.trim_panel_gaps
        normalized = str(value).strip().casefold()
        if normalized == "off":
            return
        ipc_values = {
            "rows": "1",
            "horizontally": "1",
            "rows and columns": "2",
            "both": "2",
            "on": "2",
        }
        if normalized in ipc_values:
            self._value_flag(
                "Trim panel gaps", value, "--ipc", ipc_values[normalized]
            )
        else:
            self._incompatible(
                "Trim panel gaps",
                value,
                "--ipc",
                f"invalid Trim panel gaps value: {value}",
            )

    def apply_stretch_pages_to_fill(self) -> None:
        if self.config.stretch_pages_to_fill:
            self._flag("Stretch pages to fill", "ON", "-s")

    def apply_enlarge_small_pages(self) -> None:
        if self.config.enlarge_small_pages:
            self._flag("Enlarge small pages", "ON", "-u")

    def apply_front_cover_only(self) -> None:
        if self.config.front_cover_only:
            self._flag("Front cover only", "ON", "--smartcovercrop")

    def apply_fill_screen_with_cover(self) -> None:
        if self.config.fill_screen_with_cover:
            self._flag("Fill screen with cover", "ON", "--coverfill")

    def apply_one_page_when_held_sideways(self) -> None:
        if self.config.one_page_when_held_sideways:
            self._flag(
                "One page when held sideways", "ON", "--onepagelandscape"
            )

    def apply_crop_pages_to_fill(self) -> None:
        if self.config.crop_pages_to_fill:
            self._flag("Crop pages to fill", "ON", "--wallpaper")

    # ------------------------------------------------------------------
    # Color and quality
    # ------------------------------------------------------------------
    def apply_sharper_zoom(self) -> None:
        if self.config.sharper_zoom:
            self._flag("Sharper zoom", "ON", "-q")

    def apply_keep_color(self) -> None:
        if self.config.keep_color:
            self._flag("Keep color", "ON", "--forcecolor")

    def apply_picture_quality(self) -> None:
        value = int(self.config.picture_quality)
        if not 1 <= value <= 95:
            self._incompatible(
                "Picture quality", value, "--jpeg-quality", "value must be between 1 and 95"
            )
            return
        # KCC's implicit JPEG quality depends on the device profile (85 for
        # most profiles, 90 for recent Kindle Scribe/Colorsoft profiles), so
        # the configured value is always emitted explicitly.
        self._value_flag(
            "Picture quality", value, "--jpeg-quality", str(value)
        )

    def apply_keep_pages_untouched(self) -> None:
        if self.config.keep_pages_untouched:
            self._flag("Keep pages untouched", "ON", "-n")

    def apply_page_darkness(self) -> None:
        value = float(self.config.page_darkness)
        if value == 0:
            return
        if value < 0 or value > 2:
            self._incompatible(
                "Page darkness", value, "-g", "value must be between 0 and 2"
            )
            return
        self._value_flag("Page darkness", value, "-g", _format_number(value))

    def apply_deeper_blacks(self) -> None:
        if self.config.deeper_blacks:
            self._flag("Deeper blacks", "ON", "--autolevel")

    def apply_keep_original_contrast(self) -> None:
        if self.config.keep_original_contrast:
            self._flag("Keep original contrast", "ON", "--noautocontrast")

    def apply_fix_contrast_of_color_pages(self) -> None:
        if self.config.fix_contrast_of_color_pages:
            self._flag(
                "Fix contrast of color pages", "ON", "--colorautocontrast"
            )

    def apply_remove_rainbow_effect(self) -> None:
        if self.config.remove_rainbow_effect:
            self._flag("Remove rainbow effect", "ON", "--eraserainbow")

    # ------------------------------------------------------------------
    # Your file
    # ------------------------------------------------------------------
    def apply_split_into_parts(self) -> None:
        value = self.config.split_into_parts
        if value is None:
            return
        if int(value) <= 0:
            self._incompatible(
                "Split into parts", value, "--ts", "size must be greater than zero"
            )
            return
        self._value_flag("Split into parts", value, "--ts", str(int(value)))

    def apply_skip_first(self) -> None:
        value = int(self.config.skip_first)
        if value < 0:
            self._incompatible(
                "Skip first", value, "(staging)", "value must be greater than or equal to 0"
            )
            return
        self._skip_first = value
        if value:
            self._applied.append(f"Skip first = {value} -> staging local")

    def apply_skip_last(self) -> None:
        value = int(self.config.skip_last)
        if value < 0:
            self._incompatible(
                "Skip last", value, "(staging)", "value must be greater than or equal to 0"
            )
            return
        self._skip_last = value
        if value:
            self._applied.append(f"Skip last = {value} -> staging local")

    def apply_plain_epub_for_kobo(self) -> None:
        if self.config.plain_epub_for_kobo:
            self._unavailable("Plain EPUB for Kobo", "ON", "--nokepub")

    def apply_save_pages_as_webp(self) -> None:
        if self.config.save_pages_as_webp:
            self._unavailable("Save pages as WebP", "ON", "--webp")

    def apply_smaller_jpeg_files(self) -> None:
        if self.config.smaller_jpeg_files:
            self._flag("Smaller JPEG files", "ON", "--mozjpeg")

    def apply_save_gray_pages_as_png(self) -> None:
        if self.config.save_gray_pages_as_png:
            self._flag("Save gray pages as PNG", "ON", "--forcepng")

    def apply_save_color_pages_as_png(self) -> None:
        if self.config.save_color_pages_as_png:
            self._unavailable(
                "Save color pages as PNG", "ON", "--force-png-rgb"
            )

    def apply_png_for_older_devices(self) -> None:
        if self.config.png_for_older_devices:
            self._unavailable("PNG for older devices", "ON", "--pnglegacy")

    def apply_keep_all_shades_of_gray(self) -> None:
        if self.config.keep_all_shades_of_gray:
            self._unavailable(
                "Keep all shades of gray", "ON", "--noquantize"
            )

    def apply_fit_pdf_pages_to_width(self) -> None:
        if self.config.fit_pdf_pages_to_width:
            self._flag("Fit PDF pages to the width", "ON", "--pdfwidth")

    def apply_backup_way_to_open_files(self) -> None:
        if self.config.backup_way_to_open_files:
            self._flag("Backup way to open files", "ON", "--legacyextract")

    def apply_show_under_books(self) -> None:
        if self.config.show_under_books:
            self._flag("Show under Books", "ON", "--ebok")

    def apply_title_from_file(self) -> None:
        raw = self.config.title_from_file
        if isinstance(raw, str):
            labels = {"off": 0, "series + title": 1, "title only": 2}
            mapped = labels.get(raw.strip().casefold())
            if mapped is None:
                self._incompatible(
                    "Title from the file",
                    raw,
                    "--metadatatitle",
                    f"invalid value: {raw}",
                )
                return
            value = mapped
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                self._incompatible(
                    "Title from the file",
                    raw,
                    "--metadatatitle",
                    f"invalid value: {raw}",
                )
                return
        if value == 0:
            return
        if value in (1, 2):
            self._value_flag(
                "Title from the file", value, "--metadatatitle", str(value)
            )
        else:
            self._incompatible(
                "Title from the file",
                value,
                "--metadatatitle",
                f"invalid value: {value}",
            )

    # ------------------------------------------------------------------
    # Combination validation / orchestration
    # ------------------------------------------------------------------
    def finalize(self) -> KCCCommand:
        """Validate combinations and return the assembled command."""
        # Config validation normally catches these, but keep the builder safe
        # for callers that construct ConversionConfig directly.
        if self.config.keep_wide_pages_upright and self.config.wide_pages == "Rotate":
            if not any(
                issue.option == "Keep wide pages upright"
                for issue in self._incompatibilities
            ):
                self._incompatible(
                    "Keep wide pages upright",
                    "ON",
                    "--norotate",
                    "unavailable with Wide pages = Rotate",
                )
        if (
            self.config.rotate_wide_pages_clockwise
            and self.config.keep_wide_pages_upright
        ):
            if not any(
                issue.option == "Rotate wide pages clockwise"
                for issue in self._incompatibilities
            ):
                self._incompatible(
                    "Rotate wide pages clockwise",
                    "ON",
                    "--rotateright",
                    "requires Keep wide pages upright = OFF",
                )
        return KCCCommand(
            args=list(self._args),
            skip_first=self._skip_first,
            skip_last=self._skip_last,
            profile=self._profile,
            output_format=self._output_format,
            title=self._title,
            author=self._author,
            output_dir=self._output_dir,
            applied=list(self._applied),
            incompatibilities=list(self._incompatibilities),
        )

    def apply_all(self) -> KCCCommand:
        """Apply every preset option method in a deterministic order."""
        self._args = []
        self._applied = []
        self._incompatibilities = []
        self._skip_first = 0
        self._skip_last = 0

        self.set_profile()
        self.set_output_format()

        # Order matches the canonical command in the conversion plan.  In
        # particular, ``--invertdirection`` comes before ``-r 1``.
        self.apply_webtoon_mode()
        self.apply_reading_direction()
        self.apply_zoom_into_half_pages()
        self.apply_turn_pages_other_way()
        self.apply_wide_pages()
        self.apply_line_up_two_page_scenes()
        self.apply_only_resize_pages()
        self.apply_keep_wide_pages_upright()
        self.apply_rotate_wide_pages_clockwise()
        self.apply_stack_strips_two_by_two()
        self.apply_basic_double_tap_zoom()
        self.apply_zoom_down_one_side_first()

        self.apply_trim_empty_margins()
        self.apply_keep_margin()
        self.apply_edge_color()
        self.apply_trim_strength()
        self.apply_trim_limit()
        self.apply_trim_panel_gaps()
        self.apply_stretch_pages_to_fill()
        self.apply_enlarge_small_pages()
        self.apply_front_cover_only()
        self.apply_fill_screen_with_cover()
        self.apply_one_page_when_held_sideways()
        self.apply_crop_pages_to_fill()

        self.apply_sharper_zoom()
        self.apply_keep_color()
        self.apply_picture_quality()
        self.apply_keep_pages_untouched()
        self.apply_page_darkness()
        self.apply_deeper_blacks()
        self.apply_keep_original_contrast()
        self.apply_fix_contrast_of_color_pages()
        self.apply_remove_rainbow_effect()

        self.apply_split_into_parts()
        self.apply_skip_first()
        self.apply_skip_last()
        self.apply_plain_epub_for_kobo()
        self.apply_save_pages_as_webp()
        self.apply_smaller_jpeg_files()
        self.apply_save_gray_pages_as_png()
        self.apply_save_color_pages_as_png()
        self.apply_png_for_older_devices()
        self.apply_keep_all_shades_of_gray()
        self.apply_fit_pdf_pages_to_width()
        self.apply_backup_way_to_open_files()
        self.apply_show_under_books()
        self.apply_title_from_file()

        return self.finalize()

    def build(self) -> KCCCommand:
        """Alias for :meth:`apply_all`."""
        return self.apply_all()
