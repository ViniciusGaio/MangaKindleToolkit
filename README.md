# Manga Kindle Toolkit

Unified tool that organizes manga chapter folders into volume folders and,
optionally, converts those volumes into ebook files for Kindle using the local
KCC CLI.

The organizer is the core flow: it keeps the original volume and chapter rules
and does not require any third-party Python packages. Conversion is optional
and uses the standalone Kindle Comic Converter (KCC) command-line engine
configured through `config-manga-conversion.ini`.

All console messages, code, comments and documentation are in English.

## Flow

1. **Select the manga root folder.**
2. **Configure volumes and chapters** (same rules as the organizer).
   - Enter a number to work with volumes `1` to `N`.
   - Enter two numbers to work with a range (for example `4 8`).
   - Enter `0` for a **single volume**: the volume folder is named `Volume`
     and no `Vol X` suffix is added to the output title/filename.
     - Enter the start and end chapters to choose a range.
     - Press **Enter** at the starting chapter prompt to use **all available
       chapters** found from first to last.
   - Enter the same number twice (for example `9 9`) to generate **only that
     volume**, asking for its start and end chapters.
   - **Manual start override:** at any volume prompt that asks for the end
     chapter, you can enter two numbers `START END` (for example `31.6 41`) to
     override the automatically suggested start chapter and set the end
     chapter. Both chapters must exist in the root folder, and the resulting
     range must not overlap chapters already selected for another configured
     volume. This is useful when a volume ends on a decimal chapter (for
     example `31.5`) and the automatic next start would round up to `32`,
     skipping `31.6`.
   - Type `/convert` at the volume prompt to skip configuration and
     organization and convert existing `Volume` folders directly.
   - Available commands: `/help`, `/reset`, `/reset-cap` (go back during volume
     configuration) and `/convert`.
3. **Choose delete or copy mode** for the original chapter folders.
4. **Choose whether to generate output files.**
   - If yes, the tool loads and validates `config-manga-conversion.ini`,
     checks dependencies and probes the KCC CLI before asking for metadata.
   - If configuration, dependencies or KCC compatibility fail, the tool
     reports what is wrong and continues with organization only (or cancels
     direct conversion in `/convert` mode).
   - When checks pass, the active configuration is shown, including any
     non-blocking warnings, and the tool asks for:
     - **Manga name** (defaults to the selected folder name).
     - **Author name** (required).
5. **Confirm processing.**
6. **Organizer runs**, creating or updating the `Volume`/`Volume X` folders.
7. **If conversion was enabled and checks passed**, each processed volume is
   converted with a per-volume progress bar.
8. Generated files are written to `Mobi Files/` inside the manga folder.

## Requirements

| Dependency | Source | Notes |
|---|---|---|
| **Python 3.8 or newer** | Official Python downloads: <https://www.python.org/downloads/> | Only the Python standard library is used; no Pillow or Calibre needed. |
| **KCC CLI v13.0.4 or newer** | GitHub: <https://github.com/ciromattia/kcc> and releases: <https://github.com/ciromattia/kcc/releases> | Required for conversion. Download the standalone CLI executable from the KCC releases page. |
| **Amazon KindleGen** | External Amazon tool (not on GitHub): distributed with **Amazon Kindle Previewer 3** at <https://www.amazon.com/Kindle-Previewer/b?node=21381615011> | Required for `MOBI` output. Install Kindle Previewer 3, which bundles `kindlegen.exe`, or download KindleGen separately from Amazon. |

The organizer itself needs no external tools. KCC and KindleGen are only
checked when conversion is requested.

### KCC CLI setup

KCC is an open-source project on GitHub:

- Repository: <https://github.com/ciromattia/kcc>
- Releases: <https://github.com/ciromattia/kcc/releases>

Download the standalone KCC CLI executable from the releases page (for
example `tool_cli_c2e_13.0.4_AMD64.exe`) and place it in the project:

```text
mangaToolKit/
  tools/
    kcc/
      tool_cli_c2e_13.0.4_AMD64.exe
```

The toolkit also detects `tools/kcc/kcc-c2e.exe` and the newest
`tools/kcc/tool_cli_c2e_*.exe`. Search order:

1. `KCC_C2E_PATH` environment variable (path to the executable).
2. `tools/kcc/kcc-c2e.exe`.
3. Newest `tools/kcc/tool_cli_c2e_*.exe`.
4. `kcc-c2e.exe`, `kcc-c2e` or `kcc-c2e.py` on `PATH`.
5. Optional fallback to an installed `kindlecomicconverter` Python module
   from the same KCC project (GitHub link above).

At conversion time the toolkit runs `kcc-c2e --help` to detect the version and
supported flags. Conversion is blocked if the version is older than `13.0.4`
or if any active configuration option requires a flag that the detected KCC
does not support. Options are never silently removed or replaced.

### KindleGen setup

KindleGen is Amazon's proprietary ebook compiler and is **not distributed via
GitHub**. The recommended installation is **Amazon Kindle Previewer 3**, which
includes `kindlegen.exe`:

- Official Amazon Kindle Previewer 3 download page:
  <https://www.amazon.com/Kindle-Previewer/b?node=21381615011>
- Install Kindle Previewer 3 for Windows or macOS and let the toolkit detect
  `kindlegen.exe` automatically in the standard installation folders
  (including Microsoft Store installations).
- If you downloaded KindleGen separately from Amazon, place `kindlegen.exe` in
  `C:\Tools\kindlegen.exe` or in a folder on `PATH`.
- You can also set `KINDLEGEN_PATH` to the executable or to its containing
  folder.

KindleGen is checked before conversion only when the configured output format
requires it (`MOBI`).

## Usage

Double-click `run.bat`, or run:

```powershell
python MangaKindleToolkit.py
```

`run.bat` finds a Python 3 interpreter, enables UTF-8 console output (safe for
accented folder names) and pauses when the script exits with an error.

## Configuration

Conversion settings live in the project root:

```text
config-manga-conversion.ini
```

The file is UTF-8 INI with an optional `MANGA_TOOLKIT_CONFIG` environment
variable override. Each option has comments listing accepted values and a
short description. Sections:

- `[Reading]` - reading direction, wide pages, webtoon mode and panel options.
- `[Fit to screen]` - cropping, margins, borders, cover and scaling options.
- `[Color and quality]` - zoom quality, JPEG quality, gamma, contrast and
  color options.
- `[Your file]` - splitting, skipped pages, image storage, output metadata and
  PDF options.
- `[Converter]` - optional toolkit section (defaults: `Device profile = KV`,
  `Output format = MOBI`).

Supported output formats: `MOBI`, `EPUB`, `CBZ` and `KFX`.

### Choosing the device profile

Set `Device profile` in `[Converter]` to match your reading device. The table
below lists every profile code accepted by the toolkit. KCC profile codes do
not always follow the generation number printed on the device box, so check
the mappings carefully.

#### Kindle profiles

| Profile | Device |
|---|---|
| `K1` | Kindle 1 |
| `K2` | Kindle 2 |
| `KDX` | Kindle DX/DXG |
| `K34` | Kindle Keyboard/Touch |
| `K57` | Kindle 5/7 |
| `KPW` | Kindle Paperwhite 1/2 |
| `KV` | Kindle Voyage (default profile) |
| `KPW34` | Kindle Paperwhite 3/4/Oasis |
| `K810` | Kindle 8/10 |
| `KO` | Kindle Oasis 2/3 |
| `K11` | Kindle 11/2026 |
| `KPW5` | Kindle Paperwhite 5/Signature Edition (11th generation, 2021, 6.8-inch screen; not the 12th generation) |
| `KPW6` | Kindle Paperwhite 6/2026 (12th generation, 2024, Paperwhite and Paperwhite Signature Edition, 7-inch 1264x1680 screen) |
| `K1920` | Kindle 1440x1920 |
| `KS1860` | Kindle 1860 |
| `KS1920` | Kindle 1920 |
| `KS1240` | Kindle 1240 |
| `KS1324` | Kindle 1324 |
| `KS` | Kindle Scribe 1/2 |
| `KCS` | Kindle Colorsoft |
| `KS3` | Kindle Scribe 3 |
| `KSCS` | Kindle Scribe Colorsoft |

For the **Kindle Paperwhite Signature Edition 12th generation (2024)**, use
`KPW6`. The fixed resolution `1264x1680` also matches its screen exactly and
can be used as an alternative.

#### Kobo profiles

| Profile | Device |
|---|---|
| `KoMT` | Kobo Mini/Touch |
| `KoG` | Kobo Glo |
| `KoGHD` | Kobo Glo HD |
| `KoA` | Kobo Aura |
| `KoAHD` | Kobo Aura HD |
| `KoAH2O` | Kobo Aura H2O |
| `KoAO` | Kobo Aura ONE |
| `KoN` | Kobo Nia |
| `KoC` | Kobo Clara HD/Kobo Clara 2E/Kobo Clara BW |
| `KoCC` | Kobo Clara Colour |
| `KoL` | Kobo Libra H2O/Kobo Libra 2 |
| `KoLC` | Kobo Libra Colour |
| `KoF` | Kobo Forma |
| `KoS` | Kobo Sage |
| `KoE` | Kobo Elipsa |

#### reMarkable profiles

| Profile | Device |
|---|---|
| `Rmk1` | reMarkable 1 |
| `Rmk2` | reMarkable 2 |
| `RmkPP` | reMarkable Paper Pro |
| `RmkPPMove` | reMarkable Paper Pro Move |

#### Fixed-resolution and other profiles

| Profile | Meaning |
|---|---|
| `1072x1448` | Fixed target resolution, 1072x1448 pixels |
| `1264x1680` | Fixed target resolution, 1264x1680 pixels (also matches the 12th generation Paperwhite) |
| `1404x1872` | Fixed target resolution, 1404x1872 pixels |
| `1536x2048` | Fixed target resolution, 1536x2048 pixels |
| `1650x2200` | Fixed target resolution, 1650x2200 pixels |
| `1860x2480` | Fixed target resolution, 1860x2480 pixels |
| `2400x3200` | Fixed target resolution, 2400x3200 pixels |
| `OTHER` | Generic profile for other devices |

### Validation and safety rules

- Section and key names are case-insensitive; duplicate sections or keys are
  rejected (also across letter cases).
- Missing sections/keys, unknown sections/keys and invalid values are blocking
  configuration errors.
- Unavailable options must stay `OFF`:
  - `Basic double-tap zoom`
  - `Plain EPUB for Kobo`
  - `Save pages as WebP`
  - `Save color pages as PNG`
  - `PNG for older devices`
  - `Keep all shades of gray`
- Blocking conflicts:
  - `Keep wide pages upright = ON` with `Wide pages = Rotate`.
  - `Rotate wide pages clockwise = ON` with `Keep wide pages upright = ON`.
- Non-blocking warnings shown in the conversion summary:
  - `Deeper blacks = ON` with `Keep original contrast = ON`.
  - `Keep pages untouched = ON` while other image-processing options are
    active (KCC ignores those processing options).
- `Skip first` and `Skip last` are applied locally when staging pages, because
  KCC v13.0.4 has no CLI flags for them.
- `Picture quality` is always passed to KCC explicitly because KCC's implicit
  JPEG quality default varies by device profile.

## Direct conversion with `/convert`

After selecting the manga root folder, type `/convert` at the **volume prompt**
(this command is not available in other prompts). It skips chapter
configuration and organization and converts existing volume folders directly.

Only folders named `Volume` or `Volume X` inside the root are considered.
`Mobi Files/` is never scanned as a volume. After typing `/convert`, choose
which volumes to convert:

- `1 3 5` - volumes 1, 3 and 5
- `1-5` - volumes 1 through 5
- `0` - the bare `Volume` folder (single volume)
- Press **Enter** with no input - all available volume folders

If a requested volume does not exist, the tool reports it and asks for the
selection again. The usual configuration, dependency, KCC compatibility and
metadata checks still apply.

## Progress bar

During conversion each volume shows its own progress bar from **0% to 100%**:

- Stage label with page counts where available.
- Elapsed time and live spinner.
- Progress comes from real conversion signals: page staging, KCC processed
  image files, KindleGen page files and final output detection.
- If a volume fails, its bar stops cleanly on a new line and the remaining
  volumes are still processed.
- When output is redirected (not an interactive terminal), the bar falls back
  to periodic plain-text progress lines.

## Output naming and metadata

- Output folder: `Mobi Files/` inside the manga folder.
- Volume folder `Volume X` generates `<manga name> Vol X.<ext>`.
- Volume folder `Volume` (single volume mode) generates `<manga name>.<ext>`.
- Title metadata follows the same rule: `<manga name> Vol X` or
  `<manga name>`.
- Author metadata uses the author entered during the flow.
- Output extension follows the configured format and device profile (for
  example `.mobi`, `.epub`, `.kepub.epub` for Kobo profiles, `.cbz` or
  `.kfx`).
- If KCC splits a volume into multiple files, all parts are saved in
  `Mobi Files/` with numbered suffixes such as `<name> (2).mobi`.
- Accents are normalized and Windows-invalid filename characters are replaced
  with `-`.
- Page processing, cover handling, rotation, cropping and resizing are done by
  KCC according to `config-manga-conversion.ini`.

## Folder structure

Input (chapters downloaded by Hakuneko or similar):

```text
Manga Directory/
  Chapter 1/
    001.png
    002.png
  Chapter 2/
    001.png
  Chapter 129.5/
    ...
```

After organization and optional conversion:

```text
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

In single volume mode (`0`), the folder is named `Volume` and the output has
no volume suffix:

```text
Manga Directory/
  Volume/
    001.png
    002.png
  Mobi Files/
    Manga Name.mobi
```

## Temporary files and cleanup

- Each volume is staged in a temporary folder using sequential page names and
  hard links when possible (copy fallback otherwise). Original pages are never
  modified. Staging is removed after success or failure.
- KCC runs in an isolated temporary workspace with its own `TMP`/`TEMP`/
  `TMPDIR`. KCC output is moved to `Mobi Files/` and temporary files are
  removed in all cases.
- The converter runs KCC without a shell, enforces a timeout and reports the
  last KCC log lines when a volume fails.

## Project structure

```text
MangaKindleToolkit.py        # entry point
run.bat                      # Windows launcher
README.md                    # this file
config-manga-conversion.ini  # conversion configuration with option comments
manga_toolkit/
  __init__.py
  app.py                     # flow orchestration
  console.py                 # console colors, input helpers and progress bar
  converter.py               # per-volume conversion with progress feedback
  dependencies.py            # KCC CLI and KindleGen discovery/checks
  organizer.py               # core organizer
  kcc_config.py              # INI loading, validation, warnings and summary
  kcc_command.py             # preset option -> KCC flag builder
  kcc_engine.py              # KCC capability probing and isolated execution
  kcc_formats.py             # image/input/output format definitions
  kcc_input.py               # image listing, staging and archive helpers
  kcc_profiles.py            # supported device profiles
tools/
  kcc/
    tool_cli_c2e_13.0.4_AMD64.exe  # local KCC CLI (not versioned in Git)
```
