"""Auxiliary MOBI converter.

Ported from the original projectConverter script.  The converter no longer
asks for the manga directory: the unified application passes the root folder
and the exact volume folders that were just created by the organizer.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional
from xml.sax.saxutils import escape as xml_escape

from .console import print_color, say, write_warning
from .dependencies import CALIBRE_EXECUTABLE

# Folder created inside the manga directory to hold the generated MOBI files.
OUTPUT_FOLDER_NAME = "Mobi Files"

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}

# Kindle standard aspect ratio (3:4, width:height).
KINDLE_ASPECT_RATIO = 3 / 4


def _load_pil():
    """Import Pillow only when it is actually needed.

    Keeping the import lazy lets the organizer run even when Pillow is not
    installed; the application checks dependencies before enabling conversion.
    """
    from PIL import Image

    return Image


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


def get_kindle_dimensions(width: int, height: int) -> tuple[int, int]:
    """Return the closest 3:4 dimensions to the original resolution.

    The target keeps (or increases) both original dimensions, so larger
    source images stay high-resolution instead of being forced to 600x800.
    """
    target_height = max(height, round(width / KINDLE_ASPECT_RATIO))
    target_width = round(target_height * KINDLE_ASPECT_RATIO)

    if target_width < width:
        target_width = width
        target_height = round(width / KINDLE_ASPECT_RATIO)

    return max(1, target_width), max(1, target_height)


def volume_sort_key(volume_path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)", volume_path.name)
    # The bare "Volume" folder (single volume) sorts first.
    number = int(match.group(1)) if match else 0
    return number, volume_path.name.lower()


# ============================================
# Image processing
# ============================================
def get_image_dimensions(img_path: Path) -> tuple[int, int]:
    Image = _load_pil()
    with Image.open(img_path) as img:
        return img.size


def is_horizontal(img_path: Path) -> bool:
    width, height = get_image_dimensions(img_path)
    return width > height


def _save_as_png(img, output_path: Path) -> None:
    """Save a PIL image as PNG, converting modes that PNG cannot store."""
    if img.mode in ("CMYK", "YCbCr"):
        img = img.convert("RGB")
    img.save(output_path, format="PNG", optimize=True, quality=95)


def copy_image_as_png(img_path: Path, output_path: Path) -> None:
    """Copy an image to the EPUB folder, guaranteeing real PNG content."""
    Image = _load_pil()

    # Verify the file is actually an image before copying it. A file with a
    # .png extension may really be a JPEG (or garbage); copying it as-is while
    # declaring image/png in the EPUB can break readers.
    with Image.open(img_path) as img:
        actual_format = img.format

    if img_path.suffix.lower() == ".png" and actual_format == "PNG":
        shutil.copy2(img_path, output_path)
        return

    with Image.open(img_path) as img:
        _save_as_png(img, output_path)


def rotate_image_counter_clockwise(img_path: Path, output_path: Path) -> None:
    """Rotate the image 90 degrees counter-clockwise."""
    Image = _load_pil()
    with Image.open(img_path) as img:
        # PIL rotates counter-clockwise for positive angles, so +90 is the
        # counter-clockwise direction (a -90 rotation would turn it clockwise).
        rotated = img.rotate(90, expand=True)
        _save_as_png(rotated, output_path)


def resize_to_kindle_dimensions(img_path: Path, output_path: Path) -> None:
    """Resize the image to the closest 3:4 resolution, preserving detail."""
    Image = _load_pil()
    with Image.open(img_path) as img:
        width, height = img.size
        target_width, target_height = get_kindle_dimensions(width, height)

        if (target_width, target_height) == (width, height):
            resized = img.copy()
        else:
            resized = img.resize(
                (target_width, target_height), Image.Resampling.LANCZOS
            )

    # Save only after the source file is closed. This avoids file-lock errors
    # when img_path and output_path point to the same file on Windows.
    _save_as_png(resized, output_path)


# ============================================
# EPUB generation
# ============================================
def create_xhtml_page(
    epub_dir: Path, page_num: int, img_filename: str, is_cover: bool = False
) -> Path:
    """Create an XHTML file for an image page."""
    oebps_dir = epub_dir / "OEBPS"

    xhtml_filename = "cover.xhtml" if page_num == 1 else f"page_{page_num}.xhtml"
    img_name = Path(img_filename).name

    xhtml_content = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">
<head>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <title>Page {page_num}</title>
    <style>
        html, body {{ margin: 0; padding: 0; }}
        body {{ text-align: center; }}
        .page {{ margin: 0; padding: 0; text-align: center; }}
        img {{ display: block; margin: 0 auto; max-width: 100%; max-height: 100%; height: auto; }}
    </style>
</head>
<body>
    <div class="page" align="center">
        <img src="{img_name}" alt="Page {page_num}"/>
    </div>
</body>
</html>'''

    page_path = oebps_dir / xhtml_filename
    with open(page_path, "w", encoding="utf-8") as handle:
        handle.write(xhtml_content)

    return page_path


def create_epub_structure(epub_dir: Path) -> None:
    (epub_dir / "META-INF").mkdir()
    (epub_dir / "OEBPS").mkdir()


def create_mimetype(epub_dir: Path) -> None:
    mimetype_path = epub_dir / "mimetype"
    with open(mimetype_path, "w", encoding="utf-8") as handle:
        handle.write("application/epub+zip")


def create_meta_inf(epub_dir: Path) -> None:
    container_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>'''

    container_path = epub_dir / "META-INF" / "container.xml"
    with open(container_path, "w", encoding="utf-8") as handle:
        handle.write(container_xml)


def create_content_opf(epub_dir: Path, title: str, author: str, pages: list) -> None:
    """Create content.opf with metadata and manifest."""
    oebps_dir = epub_dir / "OEBPS"

    manifest_items: List[str] = []
    itemrefs: List[str] = []

    for page in pages:
        img_filename = page["image_path"].name
        xhtml_filename = page["xhtml_path"].name
        page_num = page["page_num"]

        if page["is_cover"]:
            img_id = "cover-image"
            properties = ' properties="cover-image"'
        else:
            img_id = f"image{page_num}"
            properties = ""

        manifest_items.append(
            f'    <item id="{img_id}" media-type="image/png" '
            f'href="{img_filename}"{properties}/>'
        )
        manifest_items.append(
            f'    <item id="page{page_num}" media-type="application/xhtml+xml" '
            f'href="{xhtml_filename}"/>'
        )
        itemrefs.append(f'    <itemref idref="page{page_num}" linear="yes"/>')

    content_opf = f'''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{xml_escape(title)}</dc:title>
    <dc:creator>{xml_escape(author)}</dc:creator>
    <dc:language>en</dc:language>
    <meta property="dcterms:modified">2024-01-01T00:00:00Z</meta>
    <meta name="cover" content="cover-image"/>
  </metadata>
  <manifest>
{chr(10).join(manifest_items)}
  </manifest>
  <spine>
{chr(10).join(itemrefs)}
  </spine>
</package>'''

    opf_path = oebps_dir / "content.opf"
    with open(opf_path, "w", encoding="utf-8") as handle:
        handle.write(content_opf)


def create_content_ncx(epub_dir: Path, title: str, pages: list) -> None:
    """Create content.ncx navigation file."""
    oebps_dir = epub_dir / "OEBPS"

    nav_points: List[str] = []
    for page in pages:
        xhtml_filename = page["xhtml_path"].name
        page_num = page["page_num"]
        nav_points.append(
            f'''    <navPoint class="chapter" id="navPoint{page_num}" playOrder="{page_num}">
      <navLabel><text>Page {page_num}</text></navLabel>
      <content src="{xhtml_filename}"/>
    </navPoint>'''
        )

    content_ncx = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE ncx PUBLIC "-//NTI//DTD Ncx 2005-04-04//EN" "http://www.daisy.org/z3986/2005/doc/ncx-2005-04-04.dtd">
<ncx xmlns="http://www.idpf.org/2005/01/ncx" version="2005-1" lang="en">
  <head>
    <meta name="sortid" content="0000"/>
    <meta name="generator" content="Image to MOBI Converter"/>
  </head>
  <docTitle><text>{xml_escape(title)}</text></docTitle>
  <navMap>
{chr(10).join(nav_points)}
  </navMap>
</ncx>'''

    ncx_path = oebps_dir / "content.ncx"
    with open(ncx_path, "w", encoding="utf-8") as handle:
        handle.write(content_ncx)


def create_epub_zip(epub_dir: Path, epub_path: Path) -> None:
    """Create the EPUB file as a ZIP with the correct structure."""
    with zipfile.ZipFile(epub_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(
            epub_dir / "mimetype", "mimetype", compress_type=zipfile.ZIP_STORED
        )

        for root, _dirs, files in os.walk(epub_dir):
            for file in files:
                file_path = Path(root) / file
                arcname = file_path.relative_to(epub_dir)
                if str(arcname) != "mimetype":
                    archive.write(file_path, arcname)


def convert_epub_to_mobi(
    epub_path: Path, mobi_path: Path, calibre_executable: Path = CALIBRE_EXECUTABLE
) -> bool:
    """Convert EPUB to MOBI using Calibre's ebook-convert."""
    if not calibre_executable.is_file():
        write_warning(f"Calibre not found at: {calibre_executable}")
        return False

    try:
        result = subprocess.run(
            [
                str(calibre_executable),
                str(epub_path),
                str(mobi_path),
                # Include KF8 (new format) alongside MOBI6. MOBI6 stores fixed
                # pixel sizes and crops large images on modern Kindles; KF8
                # scales and centers them to the screen.
                "--mobi-file-type",
                "both",
            ],
            capture_output=True,
            text=True,
            timeout=600,
        )

        if result.returncode == 0:
            return True

        print_color(f"    Error: {result.stderr}", "red")
        return False
    except FileNotFoundError:
        write_warning("'ebook-convert' not found. Please verify Calibre is installed.")
        return False
    except subprocess.TimeoutExpired:
        write_warning("Conversion timeout.")
        return False
    except Exception as exc:  # keep the flow alive on unexpected Calibre errors
        write_warning(f"Conversion error: {exc}")
        return False


# ============================================
# Converter
# ============================================
class MobiConverter:
    """Convert already-structured volume folders into MOBI files."""

    def __init__(self, calibre_executable: Path = CALIBRE_EXECUTABLE) -> None:
        self.calibre_executable = calibre_executable

    def convert(
        self,
        volume_paths: Iterable[Path],
        output_dir: Path,
        manga_name: str,
        author: str,
        resize_to_kindle: bool = True,
    ) -> List[str]:
        """Convert every existing volume folder and return the generated files."""
        volumes = sorted(
            (path for path in volume_paths if path.is_dir()),
            key=volume_sort_key,
        )

        if not volumes:
            write_warning("No volume folders found for MOBI conversion.")
            return []

        if output_dir.exists() and not output_dir.is_dir():
            write_warning(
                f"Cannot create output folder '{output_dir}': a file with that "
                "name already exists. Rename or remove it and try again."
            )
            return []

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            write_warning(f"Cannot create output folder '{output_dir}': {exc}")
            return []

        say()
        print_color("=== MOBI Generation ===", "cyan")
        print_color(f"Found {len(volumes)} volume(s) to convert.", "yellow")

        generated: List[str] = []
        for volume in volumes:
            try:
                mobi_path = self._process_volume(
                    volume,
                    output_dir,
                    manga_name,
                    author,
                    resize_to_kindle,
                )
            except Exception as exc:  # one bad volume must not abort the rest
                write_warning(
                    f"Skipping volume '{volume.name}' due to an unexpected "
                    f"error: {exc}"
                )
                mobi_path = None
            if mobi_path:
                generated.append(mobi_path)

        say()
        if generated:
            print_color(f"MOBI files generated: {len(generated)}", "green")
        else:
            print_color("No MOBI files were generated.", "yellow")

        return generated

    def _process_volume(
        self,
        volume_path: Path,
        output_dir: Path,
        manga_name: str,
        author: str,
        resize_to_kindle: bool,
    ) -> Optional[str]:
        volume_name = volume_path.name
        title = build_title(manga_name, volume_name)

        images = [
            file
            for file in sorted(
                volume_path.iterdir(), key=lambda item: get_image_number(item.name)
            )
            if file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS
        ]

        if not images:
            write_warning(f"No images found in {volume_path}")
            return None

        print_color(
            f"Processing {volume_name} ({title}) - {len(images)} image(s)",
            "cyan",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            epub_dir = temp_path / volume_name
            epub_dir.mkdir()

            create_epub_structure(epub_dir)
            create_mimetype(epub_dir)
            create_meta_inf(epub_dir)

            oebps_dir = epub_dir / "OEBPS"
            pages = []
            page_num = 0

            for img_path in images:
                # Number pages only after a successful conversion so a
                # corrupted/unreadable image leaves no gap in the EPUB.
                next_page = page_num + 1
                output_path = oebps_dir / f"image_{next_page}.png"
                is_cover = page_num == 0  # First usable image is the cover

                try:
                    if is_horizontal(img_path):
                        rotate_image_counter_clockwise(img_path, output_path)
                    else:
                        copy_image_as_png(img_path, output_path)

                    # Resize to the closest 3:4 resolution when requested.
                    if resize_to_kindle:
                        resize_to_kindle_dimensions(output_path, output_path)

                    xhtml_path = create_xhtml_page(
                        epub_dir,
                        next_page,
                        f"image_{next_page}.png",
                        is_cover,
                    )
                except Exception as exc:
                    write_warning(
                        f"Skipping unreadable image '{img_path.name}' in "
                        f"{volume_name}: {exc}"
                    )
                    try:
                        if output_path.exists():
                            output_path.unlink()
                    except OSError:
                        pass
                    continue

                page_num = next_page
                pages.append(
                    {
                        "image_path": output_path,
                        "xhtml_path": xhtml_path,
                        "page_num": page_num,
                        "is_cover": is_cover,
                    }
                )

            if not pages:
                write_warning(
                    f"No usable images found in {volume_path}; skipping volume."
                )
                return None

            create_content_opf(epub_dir, title, author, pages)
            create_content_ncx(epub_dir, title, pages)

            epub_path = temp_path / f"{volume_name}.epub"
            create_epub_zip(epub_dir, epub_path)

            mobi_path = output_dir / f"{sanitize_filename(title)}.mobi"
            if convert_epub_to_mobi(epub_path, mobi_path, self.calibre_executable):
                print_color(f"  -> {mobi_path.name}", "green")
                return str(mobi_path)

            print_color("  [ERROR] Failed to convert to MOBI", "red")
            return None
