# Manga Kindle Toolkit

Unified tool that organizes manga chapters into volume folders and, optionally,
converts those volumes into MOBI files for Kindle.

This project combines the original organizer and converter flows into a single
tool, without modifying the original projects:

The new implementation lives in `manga_toolkit/`, with `MangaKindleToolkit.py`
as the entry point.

## Flow

1. **Select the manga root folder.**
2. **Configure volumes and chapters** (same rules as the original organizer).
   - Enter a number to work with volumes `1` to `N`.
   - Enter two numbers to work with a range (e.g., `4 8`).
   - Enter `0` for a **single volume**: no `Vol X` suffix is added to the
     MOBI title/filename and the volume folder is named just `Volume`.
     - Enter the start and end chapters to choose a range.
     - Press **Enter** at the starting chapter prompt to use **all available
       chapters** (from the first to the last one found).
   - Enter the same number twice (e.g., `9 9`) to generate **only that
     volume**, asking for its start and end chapters.
   - Type `/convert` at this prompt to skip all configuration/organization and
     convert existing `Volume` folders directly (see below).
3. **Review the configuration summary.**
4. **Choose delete or copy mode** for the original chapter folders.
5. **Choose whether to generate MOBI files.**
   - If yes, the tool first checks whether **Pillow** and **Calibre** are
     available.
   - If something is missing, the tool reports it and continues with
     organization only. No conversion is attempted.
   - If dependencies are available, confirm the **manga name** (defaults to the
     selected folder name) and enter the **author name**.
   - Then choose whether to adjust images to **3:4 (Kindle standard)**. This
     improves Kindle display but increases processing time.
6. **Confirm processing.**
7. **Organizer runs**, creating/updating the `Volume X` folders.
8. **If MOBI generation was enabled and dependencies are available**, the
   converter runs over the volumes created in this session.
9. The generated files are written to `Mobi Files/` inside the manga folder.

## Requirements

- Python 3.8 or newer
- [Pillow](https://pypi.org/project/Pillow/) - required only for MOBI generation
  (`pip install pillow`)
- [Calibre](https://calibre-ebook.com/) - required only for MOBI generation.
  The converter looks for `ebook-convert.exe` at
  `C:\Program Files\Calibre2\ebook-convert.exe`. If Calibre is installed
  elsewhere, adjust `CALIBRE_EXECUTABLE` in `manga_toolkit/dependencies.py`.

The organizer itself uses only the Python standard library.

## Usage

Double-click `run.bat`, or run:

```powershell
python MangaKindleToolkit.py
```

The `.bat` finds a Python 3 interpreter, enables UTF-8 console output and keeps
the window open if the script exits with an error.

## Direct conversion with `/convert`

After selecting the manga root folder, type `/convert` at the **volume prompt**
(this command is not available in other prompts). It skips chapter
configuration, the configuration summary, delete/copy mode and organization,
going straight to MOBI conversion.

Only folders named `Volume` or `Volume X` inside the root are considered.
After typing `/convert`, choose which volumes to convert:

- `1 3 5` - volumes 1, 3 and 5
- `1-5` - volumes 1 through 5
- `0` - the bare `Volume` folder (single volume)
- Press **Enter** with no input - all Volume folders

If a requested volume does not exist, the tool reports it and asks for the
selection again. The usual MOBI checks and prompts still apply: Pillow/Calibre
verification, manga name, author and the optional 3:4 adjustment.

Naming follows the folder: `Volume` generates `<manga name>.mobi`, while
`Volume X` generates `<manga name> Vol X.mobi`.

## Folder structure

Input (chapters downloaded by Hakuneko or similar):

```
Manga Directory/
  Chapter 1/
    001.png
    002.png
  Chapter 2/
    001.png
  Chapter 129.5/
    ...
```

After organization:

```
Manga Directory/
  Volume 1/
    001.png
    002.png
  Volume 2/
    001.png
  Mobi Files/
    Manga Name Vol 1.mobi
    Manga Name Vol 2.mobi
```

In single volume mode (`0`), the folder is named `Volume` and the generated
file has no volume suffix:

```
Manga Directory/
  Volume/
    001.png
    002.png
  Mobi Files/
    Manga Name.mobi
```

## Output naming and metadata

- Output file: `<manga name> Vol X.mobi`
- Single volume mode (`0`): output file is `<manga name>.mobi`, with no
  `Vol X` suffix, and the volume folder is named just `Volume`.
- Title metadata: `<manga name> Vol X` (or just `<manga name>` in single
  volume mode)
- Authors metadata: the author entered during the flow
- The first image of each volume is used as the cover
- Horizontal images are rotated 90 degrees counter-clockwise
- Optional 3:4 aspect-ratio adjustment (increases processing time)
- Accents are normalized and Windows-invalid filename characters are replaced
  with `-`

## Dependency check

Before conversion starts, the tool performs a small check:

- Pillow must be importable.
- `ebook-convert.exe` must exist at the hard-coded Calibre path
  (`C:\Program Files\Calibre2\ebook-convert.exe` by default).

If either one is missing, the tool prints exactly what is missing and skips
conversion. In the normal flow the organizer still runs normally; in `/convert`
mode the direct conversion is cancelled.

## Notes

- The 3:4 aspect-ratio adjustment is optional and chosen per run. When
  disabled, images keep their original proportions.
- The converter only processes the `Volume X` folders created/configured in the
  current run. It does not try to convert leftover `Chapter X` folders when copy
  mode is used. The `/convert` command is the exception: it converts the
  existing `Volume`/`Volume X` folders selected by the user.
- `Mobi Files/` is created inside the manga folder and is never scanned as a
  volume.
- Temporary EPUB files are created in the system temp folder and removed
  automatically after each volume is converted.
- Processing feedback is shown per volume, not per chapter or per image.

## Project structure

```
MangaKindleToolkit.py        # entry point
run.bat                      # Windows launcher
README.md                    # this file
manga_toolkit/
  __init__.py
  app.py                     # flow orchestration
  console.py                 # shared console helpers
  converter.py               # MOBI converter module
  dependencies.py            # Pillow/Calibre checks
  organizer.py               # core organizer
```
