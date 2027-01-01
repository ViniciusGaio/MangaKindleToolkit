"""User configuration for the KCC-based manga conversion (preset Manga)."""

from __future__ import annotations

import configparser
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .kcc_formats import SUPPORTED_OUTPUT_FORMATS
from .kcc_profiles import DEFAULT_PROFILE, validate_profile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config-manga-conversion.ini"
CONFIG_ENV_VAR = "MANGA_TOOLKIT_CONFIG"

SECTION_READING = "Reading"
SECTION_FIT = "Fit to screen"
SECTION_COLOR = "Color and quality"
SECTION_FILE = "Your file"
SECTION_CONVERTER = "Converter"

SECTION_ORDER = (
    SECTION_READING,
    SECTION_FIT,
    SECTION_COLOR,
    SECTION_FILE,
    SECTION_CONVERTER,
)


@dataclass(frozen=True)
class ConfigIssue:
    """A single configuration problem."""

    section: str
    key: str
    value: str
    reason: str

    def __str__(self) -> str:
        location = " / ".join(part for part in (self.section, self.key) if part)
        if location:
            if self.value:
                return f"[{location}] value '{self.value}': {self.reason}"
            return f"[{location}]: {self.reason}"
        if self.value:
            return f"{self.value}: {self.reason}"
        return self.reason


class ConfigError(Exception):
    """Raised when the conversion configuration cannot be used."""

    def __init__(self, issues: List[ConfigIssue]) -> None:
        self.issues = list(issues)
        super().__init__("\n".join(str(issue) for issue in self.issues))


@dataclass(frozen=True)
class OptionSpec:
    """Descriptor for one option in the .ini file."""

    section: str
    key: str
    attr: str
    parser: str
    default: Any
    choices: Mapping[str, Any] = field(default_factory=dict)
    minimum: Optional[float] = None
    maximum: Optional[float] = None


# The order of this list is the canonical order used for summaries/tests.
OPTION_SPECS: List[OptionSpec] = [
    # [Reading]
    OptionSpec(SECTION_READING, "Webtoon mode", "webtoon_mode", "bool", False),
    OptionSpec(
        SECTION_READING,
        "Reading direction",
        "reading_direction",
        "enum",
        "Manga",
        {"manga": "Manga", "left to right": "Left to right"},
    ),
    OptionSpec(SECTION_READING, "Zoom into half pages", "zoom_into_half_pages", "bool", False),
    OptionSpec(
        SECTION_READING,
        "Wide pages",
        "wide_pages",
        "enum",
        "Rotate",
        {
            "split": "Split",
            "rotate": "Rotate",
            "both": "Both",
            "halves + whole page": "Both",
        },
    ),
    OptionSpec(
        SECTION_READING,
        "Line up two-page scenes",
        "line_up_two_page_scenes",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_READING,
        "Turn pages the other way",
        "turn_pages_other_way",
        "bool",
        True,
    ),
    OptionSpec(SECTION_READING, "Only resize pages", "only_resize_pages", "bool", False),
    OptionSpec(
        SECTION_READING,
        "Keep wide pages upright",
        "keep_wide_pages_upright",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_READING,
        "Rotate wide pages clockwise",
        "rotate_wide_pages_clockwise",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_READING,
        "Stack strips two by two",
        "stack_strips_two_by_two",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_READING,
        "Basic double-tap zoom",
        "basic_double_tap_zoom",
        "unavailable",
        False,
    ),
    OptionSpec(
        SECTION_READING,
        "Zoom down one side first",
        "zoom_down_one_side_first",
        "bool",
        False,
    ),
    # [Fit to screen]
    OptionSpec(
        SECTION_FIT,
        "Trim empty margins",
        "trim_empty_margins",
        "enum",
        "+ page numbers",
        {
            "off": "Off",
            "margins only": "Margins only",
            "+ page numbers": "+ page numbers",
        },
    ),
    OptionSpec(SECTION_FIT, "Keep a margin (%)", "keep_margin", "int", 0, minimum=0, maximum=100),
    OptionSpec(
        SECTION_FIT,
        "Edge color",
        "edge_color",
        "enum",
        "White",
        {"auto": "Auto", "white": "White", "black": "Black"},
    ),
    OptionSpec(
        SECTION_FIT,
        "Trim strength",
        "trim_strength",
        "float",
        0.0,
        minimum=0.0,
        maximum=3.0,
    ),
    OptionSpec(
        SECTION_FIT,
        "Trim limit",
        "trim_limit",
        "float",
        0.0,
        minimum=0.0,
        maximum=1.0,
    ),
    OptionSpec(
        SECTION_FIT,
        "Trim panel gaps",
        "trim_panel_gaps",
        "enum",
        "Off",
        {
            "off": "Off",
            "rows": "Rows",
            "horizontally": "Rows",
            "rows and columns": "Both",
            "both": "Both",
            "on": "Both",
        },
    ),
    OptionSpec(SECTION_FIT, "Stretch pages to fill", "stretch_pages_to_fill", "bool", False),
    OptionSpec(SECTION_FIT, "Enlarge small pages", "enlarge_small_pages", "bool", True),
    OptionSpec(SECTION_FIT, "Front cover only", "front_cover_only", "bool", True),
    OptionSpec(SECTION_FIT, "Fill screen with cover", "fill_screen_with_cover", "bool", True),
    OptionSpec(
        SECTION_FIT,
        "One page when held sideways",
        "one_page_when_held_sideways",
        "bool",
        False,
    ),
    OptionSpec(SECTION_FIT, "Crop pages to fill", "crop_pages_to_fill", "bool", False),
    # [Color and quality]
    OptionSpec(SECTION_COLOR, "Sharper zoom", "sharper_zoom", "bool", True),
    OptionSpec(SECTION_COLOR, "Keep color", "keep_color", "bool", False),
    OptionSpec(SECTION_COLOR, "Picture quality", "picture_quality", "quality", 95),
    OptionSpec(SECTION_COLOR, "Keep pages untouched", "keep_pages_untouched", "bool", False),
    OptionSpec(
        SECTION_COLOR,
        "Page darkness",
        "page_darkness",
        "float",
        0.0,
        minimum=0.0,
        maximum=2.0,
    ),
    OptionSpec(SECTION_COLOR, "Deeper blacks", "deeper_blacks", "bool", False),
    OptionSpec(
        SECTION_COLOR,
        "Keep original contrast",
        "keep_original_contrast",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_COLOR,
        "Fix contrast of color pages",
        "fix_contrast_of_color_pages",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_COLOR,
        "Remove rainbow effect",
        "remove_rainbow_effect",
        "bool",
        False,
    ),
    # [Your file]
    OptionSpec(
        SECTION_FILE,
        "Split into parts",
        "split_into_parts",
        "split",
        None,
    ),
    OptionSpec(SECTION_FILE, "Skip first", "skip_first", "int", 0, minimum=0),
    OptionSpec(SECTION_FILE, "Skip last", "skip_last", "int", 0, minimum=0),
    OptionSpec(
        SECTION_FILE,
        "Plain EPUB for Kobo",
        "plain_epub_for_kobo",
        "unavailable",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "Save pages as WebP",
        "save_pages_as_webp",
        "unavailable",
        False,
    ),
    OptionSpec(SECTION_FILE, "Smaller JPEG files", "smaller_jpeg_files", "bool", False),
    OptionSpec(
        SECTION_FILE,
        "Save gray pages as PNG",
        "save_gray_pages_as_png",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "Save color pages as PNG",
        "save_color_pages_as_png",
        "unavailable",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "PNG for older devices",
        "png_for_older_devices",
        "unavailable",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "Keep all shades of gray",
        "keep_all_shades_of_gray",
        "unavailable",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "Fit PDF pages to the width",
        "fit_pdf_pages_to_width",
        "bool",
        False,
    ),
    OptionSpec(
        SECTION_FILE,
        "Backup way to open files",
        "backup_way_to_open_files",
        "bool",
        False,
    ),
    OptionSpec(SECTION_FILE, "Show under Books", "show_under_books", "bool", False),
    OptionSpec(
        SECTION_FILE,
        "Title from the file",
        "title_from_file",
        "enum",
        0,
        {"off": 0, "series + title": 1, "title only": 2},
    ),
    # [Converter] (optional section, defaults are used when absent)
    OptionSpec(
        SECTION_CONVERTER,
        "Device profile",
        "device_profile",
        "profile",
        DEFAULT_PROFILE,
    ),
    OptionSpec(
        SECTION_CONVERTER,
        "Output format",
        "output_format",
        "output_format",
        "MOBI",
    ),
]

SPECS_BY_SECTION: Dict[str, Dict[str, OptionSpec]] = {}
for _spec in OPTION_SPECS:
    SPECS_BY_SECTION.setdefault(_spec.section, {})[_spec.key.casefold()] = _spec

UNAVAILABLE_ATTRS = {
    "basic_double_tap_zoom",
    "plain_epub_for_kobo",
    "save_pages_as_webp",
    "save_color_pages_as_png",
    "png_for_older_devices",
    "keep_all_shades_of_gray",
}
UNAVAILABLE_OPTION_KEYS = {
    spec.key for spec in OPTION_SPECS if spec.attr in UNAVAILABLE_ATTRS
}
REQUIRED_SECTIONS = (
    SECTION_READING,
    SECTION_FIT,
    SECTION_COLOR,
    SECTION_FILE,
)


@dataclass
class ConversionConfig:
    """Validated conversion configuration (preset Manga by default)."""

    # [Reading]
    webtoon_mode: bool = False
    reading_direction: str = "Manga"
    zoom_into_half_pages: bool = False
    wide_pages: str = "Rotate"
    line_up_two_page_scenes: bool = False
    turn_pages_other_way: bool = True
    only_resize_pages: bool = False
    keep_wide_pages_upright: bool = False
    rotate_wide_pages_clockwise: bool = False
    stack_strips_two_by_two: bool = False
    basic_double_tap_zoom: bool = False
    zoom_down_one_side_first: bool = False

    # [Fit to screen]
    trim_empty_margins: str = "+ page numbers"
    keep_margin: int = 0
    edge_color: str = "White"
    trim_strength: float = 0.0
    trim_limit: float = 0.0
    trim_panel_gaps: str = "Off"
    stretch_pages_to_fill: bool = False
    enlarge_small_pages: bool = True
    front_cover_only: bool = True
    fill_screen_with_cover: bool = True
    one_page_when_held_sideways: bool = False
    crop_pages_to_fill: bool = False

    # [Color and quality]
    sharper_zoom: bool = True
    keep_color: bool = False
    picture_quality: int = 95
    keep_pages_untouched: bool = False
    page_darkness: float = 0.0
    deeper_blacks: bool = False
    keep_original_contrast: bool = False
    fix_contrast_of_color_pages: bool = False
    remove_rainbow_effect: bool = False

    # [Your file]
    split_into_parts: Optional[int] = None
    skip_first: int = 0
    skip_last: int = 0
    plain_epub_for_kobo: bool = False
    save_pages_as_webp: bool = False
    smaller_jpeg_files: bool = False
    save_gray_pages_as_png: bool = False
    save_color_pages_as_png: bool = False
    png_for_older_devices: bool = False
    keep_all_shades_of_gray: bool = False
    fit_pdf_pages_to_width: bool = False
    backup_way_to_open_files: bool = False
    show_under_books: bool = False
    title_from_file: int = 0

    # [Converter]
    device_profile: str = DEFAULT_PROFILE
    output_format: str = "MOBI"

    # Not part of the .ini content, used for diagnostics.
    source_path: Optional[Path] = None

    def to_dict(self) -> Dict[str, Any]:
        """Return the configuration values (without the source path)."""
        result: Dict[str, Any] = {}
        for item in fields(self):
            if item.name == "source_path":
                continue
            result[item.name] = getattr(self, item.name)
        return result

    def warnings(self) -> List[str]:
        """Return non-blocking configuration warnings."""
        warnings: List[str] = []
        if self.deeper_blacks and self.keep_original_contrast:
            warnings.append(
                "Deeper blacks = ON with Keep original contrast = ON: "
                "these contrast adjustments may conflict."
            )
        if self.keep_pages_untouched:
            processing_active = any(
                [
                    self.webtoon_mode,
                    self.zoom_into_half_pages,
                    self.wide_pages != "Split",
                    self.only_resize_pages,
                    self.keep_wide_pages_upright,
                    self.rotate_wide_pages_clockwise,
                    self.stack_strips_two_by_two,
                    self.zoom_down_one_side_first,
                    self.trim_empty_margins != "Off",
                    self.keep_margin > 0,
                    self.edge_color != "Auto",
                    self.trim_strength > 0,
                    self.trim_limit > 0,
                    self.trim_panel_gaps != "Off",
                    self.stretch_pages_to_fill,
                    self.enlarge_small_pages,
                    self.front_cover_only,
                    self.fill_screen_with_cover,
                    self.one_page_when_held_sideways,
                    self.crop_pages_to_fill,
                    self.sharper_zoom,
                    self.keep_color,
                    self.page_darkness > 0,
                    self.deeper_blacks,
                    self.keep_original_contrast,
                    self.fix_contrast_of_color_pages,
                    self.remove_rainbow_effect,
                    self.smaller_jpeg_files,
                    self.save_gray_pages_as_png,
                ]
            )
            if processing_active:
                warnings.append(
                    "Keep pages untouched = ON: KCC ignores the other "
                    "image processing options."
                )
        return warnings

    def describe_active(self) -> List[str]:
        """Return human-readable active options for the console summary."""
        lines: List[str] = []
        for spec in OPTION_SPECS:
            value = getattr(self, spec.attr)
            if spec.parser == "unavailable":
                lines.append(f"{spec.key} = OFF (unavailable in the preset)")
                continue
            if spec.parser == "bool":
                if value:
                    lines.append(f"{spec.key} = ON")
                continue
            if spec.parser == "enum":
                if spec.attr == "reading_direction":
                    if value == "Manga":
                        lines.append(f"{spec.key} = {value}")
                    continue
                if spec.attr == "wide_pages":
                    lines.append(f"{spec.key} = {value}")
                    continue
                if spec.attr == "trim_empty_margins":
                    if value != "Off":
                        lines.append(f"{spec.key} = {value}")
                    continue
                if spec.attr == "edge_color":
                    if value != "Auto":
                        lines.append(f"{spec.key} = {value}")
                    continue
                if spec.attr == "trim_panel_gaps":
                    if value != "Off":
                        lines.append(f"{spec.key} = {value}")
                    continue
                if spec.attr == "title_from_file":
                    if value:
                        label = {1: "Series + title", 2: "Title only"}.get(value, value)
                        lines.append(f"{spec.key} = {label}")
                    continue
            if spec.parser == "quality":
                lines.append(f"{spec.key} = {value}")
                continue
            if spec.parser == "split":
                if value is not None:
                    lines.append(f"{spec.key} = {value} MB")
                continue
            if spec.parser == "int":
                if spec.attr in ("skip_first", "skip_last"):
                    if value:
                        lines.append(f"{spec.key} = {value}")
                elif value:
                    lines.append(f"{spec.key} = {value}")
                continue
            if spec.parser == "float":
                if value > 0:
                    lines.append(f"{spec.key} = {value:g}")
                continue
            if spec.parser in ("profile", "output_format"):
                lines.append(f"{spec.key} = {value}")
        return lines


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
def _parse_int(
    raw: str,
    spec: OptionSpec,
    issues: List[ConfigIssue],
) -> Optional[int]:
    text = raw.strip()
    try:
        value = int(text)
    except ValueError:
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                "invalid integer value",
            )
        )
        return None
    if spec.minimum is not None and value < spec.minimum:
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                f"must be greater than or equal to {spec.minimum:g}",
            )
        )
        return None
    if spec.maximum is not None and value > spec.maximum:
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                f"must be less than or equal to {spec.maximum:g}",
            )
        )
        return None
    return value


def _parse_float(
    raw: str,
    spec: OptionSpec,
    issues: List[ConfigIssue],
) -> Optional[float]:
    text = raw.strip().replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        issues.append(
            ConfigIssue(spec.section, spec.key, raw, "invalid numeric value")
        )
        return None
    if value != value or value in (float("inf"), float("-inf")):
        issues.append(
            ConfigIssue(spec.section, spec.key, raw, "invalid numeric value")
        )
        return None
    if spec.minimum is not None and value < spec.minimum:
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                f"must be greater than or equal to {spec.minimum:g}",
            )
        )
        return None
    if spec.maximum is not None and value > spec.maximum:
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                f"must be less than or equal to {spec.maximum:g}",
            )
        )
        return None
    return value


def _parse_value(
    raw: str,
    spec: OptionSpec,
    issues: List[ConfigIssue],
) -> Any:
    text = raw.strip()
    if spec.parser == "unavailable":
        if text.casefold() == "off":
            return False
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                "option unavailable in the preset; keep OFF",
            )
        )
        return None

    if spec.parser == "bool":
        normalized = text.casefold()
        if normalized == "on":
            return True
        if normalized == "off":
            return False
        issues.append(
            ConfigIssue(spec.section, spec.key, raw, "invalid boolean value (use ON or OFF)")
        )
        return None

    if spec.parser == "enum":
        lookup = {str(key).casefold(): value for key, value in spec.choices.items()}
        normalized = text.casefold()
        if normalized in lookup:
            return lookup[normalized]
        allowed = ", ".join(
            dict.fromkeys(str(value) for value in spec.choices.values())
        )
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                f"invalid value; accepted options: {allowed}",
            )
        )
        return None

    if spec.parser == "int":
        return _parse_int(text, spec, issues)

    if spec.parser == "float":
        return _parse_float(text, spec, issues)

    if spec.parser == "quality":
        if re.fullmatch(r"\d{1,3}", text):
            value = int(text)
        else:
            match = re.search(r"\((\d{1,3})\)\s*$", text)
            if match:
                value = int(match.group(1))
            elif text.casefold() in ("highest quality", "highest"):
                value = 95
            else:
                issues.append(
                    ConfigIssue(
                        spec.section,
                        spec.key,
                        raw,
                        "invalid quality; use an integer from 1 to 95 or a label such as 'Highest quality (95)'",
                    )
                )
                return None
        if not 1 <= value <= 95:
            issues.append(
                ConfigIssue(
                    spec.section,
                    spec.key,
                    raw,
                    "quality must be between 1 and 95",
                )
            )
            return None
        return value

    if spec.parser == "split":
        normalized = text.casefold()
        fixed = {
            "off, one file": None,
            "off": None,
            "email, 50 mb": 50,
            "web upload, 200 mb": 200,
            "remarkable, 100 mb": 100,
        }
        if normalized in fixed:
            return fixed[normalized]
        match = re.fullmatch(r"(\d+)\s*mb", normalized)
        if match:
            value = int(match.group(1))
            if value <= 0:
                issues.append(
                    ConfigIssue(
                        spec.section,
                        spec.key,
                        raw,
                        "size in MB must be greater than zero",
                    )
                )
                return None
            return value
        issues.append(
            ConfigIssue(
                spec.section,
                spec.key,
                raw,
                "invalid value; use 'Off, one file', 'Email, 50 MB', "
                "'Web upload, 200 MB', 'reMarkable, 100 MB' or 'N MB'",
            )
        )
        return None

    if spec.parser == "profile":
        try:
            return validate_profile(text)
        except ValueError as exc:
            issues.append(ConfigIssue(spec.section, spec.key, raw, str(exc)))
            return None

    if spec.parser == "output_format":
        normalized = text.upper()
        if normalized not in SUPPORTED_OUTPUT_FORMATS:
            allowed = ", ".join(SUPPORTED_OUTPUT_FORMATS)
            issues.append(
                ConfigIssue(
                    spec.section,
                    spec.key,
                    raw,
                    f"invalid format; accepted options: {allowed}",
                )
            )
            return None
        return normalized

    issues.append(ConfigIssue(spec.section, spec.key, raw, "unknown option type"))
    return None


def resolve_config_path(path: Optional[Path] = None) -> Path:
    """Resolve the configuration file path (argument or env override)."""
    if path is not None:
        return Path(path).expanduser()
    override = os.environ.get(CONFIG_ENV_VAR)
    if override and override.strip():
        return Path(override.strip()).expanduser()
    return DEFAULT_CONFIG_PATH


def load_config(path: Optional[Path] = None) -> ConversionConfig:
    """Load, validate and return ``config-manga-conversion.ini``."""
    config_path = resolve_config_path(path)
    if not config_path.is_file():
        raise ConfigError(
            [
                ConfigIssue(
                    "",
                    "",
                    str(config_path),
                    "configuration file not found",
                )
            ]
        )

    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str  # keep original casing during inspection
    try:
        # ``utf-8-sig`` accepts plain UTF-8 and strips an optional BOM saved by
        # Windows editors, while still rejecting invalid byte sequences.
        content = config_path.read_text(encoding="utf-8-sig")
        parser.read_string(content, source=str(config_path))
    except UnicodeDecodeError as exc:
        raise ConfigError(
            [ConfigIssue("", "", str(config_path), f"file is not valid UTF-8: {exc}")]
        ) from exc
    except configparser.Error as exc:
        raise ConfigError(
            [ConfigIssue("", "", str(config_path), f"invalid INI: {exc}")]
        ) from exc

    issues: List[ConfigIssue] = []
    raw_values: Dict[tuple[str, str], str] = {}

    # Keys without a section end up in DEFAULT; reject them explicitly.
    for key, value in parser.defaults().items():
        issues.append(
            ConfigIssue("(no section)", key, value, "key outside a valid section")
        )

    canonical_sections = {name.casefold(): name for name in SECTION_ORDER}
    seen_sections: set[str] = set()
    for section_name in parser.sections():
        canonical_section = canonical_sections.get(section_name.strip().casefold())
        if canonical_section is None:
            issues.append(
                ConfigIssue(
                    section_name,
                    "",
                    "",
                    f"unknown section; valid sections: {', '.join(SECTION_ORDER)}",
                )
            )
            continue
        if canonical_section in seen_sections:
            issues.append(
                ConfigIssue(
                    canonical_section,
                    "",
                    "",
                    "duplicate section (section names are case-insensitive)",
                )
            )
            continue
        seen_sections.add(canonical_section)
        specs = SPECS_BY_SECTION[canonical_section]
        for key, value in parser.items(section_name):
            spec = specs.get(key.strip().casefold())
            if spec is None:
                issues.append(
                    ConfigIssue(
                        canonical_section,
                        key,
                        value,
                        "unknown key",
                    )
                )
                continue
            slot = (canonical_section, spec.attr)
            if slot in raw_values:
                issues.append(
                    ConfigIssue(
                        canonical_section,
                        spec.key,
                        value,
                        "duplicate key (key names are case-insensitive)",
                    )
                )
                continue
            raw_values[slot] = value

    # Required preset sections must exist and contain every preset key.
    present_sections = {
        canonical_sections.get(name.strip().casefold()) for name in parser.sections()
    }
    for section_name in REQUIRED_SECTIONS:
        if section_name not in present_sections:
            issues.append(
                ConfigIssue(section_name, "", "", "required section missing")
            )

    for spec in OPTION_SPECS:
        if spec.section == SECTION_CONVERTER:
            continue
        if (spec.section, spec.attr) not in raw_values:
            # Do not add a duplicate "missing key" error when the whole section
            # is already missing.
            if spec.section in present_sections:
                issues.append(
                    ConfigIssue(spec.section, spec.key, "", "required key missing")
                )

    values: Dict[str, Any] = {}
    for spec in OPTION_SPECS:
        if (spec.section, spec.attr) in raw_values:
            parsed = _parse_value(raw_values[(spec.section, spec.attr)], spec, issues)
            if parsed is not None or spec.parser in ("split",):
                values[spec.attr] = parsed
        elif spec.section == SECTION_CONVERTER:
            values[spec.attr] = spec.default

    if issues:
        raise ConfigError(issues)

    config = ConversionConfig(**values, source_path=config_path)

    conflict_issues: List[ConfigIssue] = []
    if config.keep_wide_pages_upright and config.wide_pages == "Rotate":
        conflict_issues.append(
            ConfigIssue(
                SECTION_READING,
                "Keep wide pages upright",
                "ON",
                "unavailable with Wide pages = Rotate",
            )
        )
    if config.rotate_wide_pages_clockwise and config.keep_wide_pages_upright:
        conflict_issues.append(
            ConfigIssue(
                SECTION_READING,
                "Rotate wide pages clockwise",
                "ON",
                "requires Keep wide pages upright = OFF",
            )
        )
    if conflict_issues:
        raise ConfigError(conflict_issues)
    return config
