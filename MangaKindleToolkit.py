#!/usr/bin/env python3
"""Manga Kindle Toolkit - entry point.

Unified application:
- Core: organizes manga chapters into volume folders.
- Optional module: converts those volume folders into MOBI files for Kindle.

Run with:
    python MangaKindleToolkit.py
"""

from __future__ import annotations

import sys


def _configure_utf8_console() -> None:
    """Make console output safe for accented folder names on Windows."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main() -> int:
    _configure_utf8_console()

    from manga_toolkit.app import main as app_main

    return app_main()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print()
        sys.exit(130)
    except Exception as exc:  # report a clean message instead of a raw traceback
        from manga_toolkit.console import write_error

        write_error(str(exc))
        sys.exit(1)
