"""Console helpers shared by every part of the toolkit.

The organizer and the converter both talk to the user through this module so
the whole application has a single, consistent output style.
"""

from __future__ import annotations

import os
import re
import sys

# ---------------------------------------------------------------------------
# Console colors (equivalent to Write-Host -ForegroundColor)
# ---------------------------------------------------------------------------
ANSI_RESET = "\033[0m"
ANSI_COLORS = {
    "cyan": "\033[36m",
    "white": "\033[97m",
    "green": "\033[32m",
    "yellow": "\033[93m",
    "darkgray": "\033[90m",
    "gray": "\033[37m",
    "blue": "\033[34m",
    "darkyellow": "\033[33m",
    "red": "\033[91m",
}

YES_RE = re.compile(r"[Yy]")


def _enable_ansi_on_windows() -> bool:
    """Enable Virtual Terminal Processing so ANSI colors work in conhost."""
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        return True
    except Exception:
        return False


USE_COLOR = bool(getattr(sys.stdout, "isatty", lambda: False)()) and _enable_ansi_on_windows()


def say(text: str = "") -> None:
    """Write a plain line."""
    print(text, flush=True)


def print_color(text: str = "", color: str | None = None) -> None:
    """Write a colored line (falls back to plain text when colors are off)."""
    if USE_COLOR and color:
        print(f"{ANSI_COLORS[color]}{text}{ANSI_RESET}", flush=True)
    else:
        print(text, flush=True)


def write_error(message: str) -> None:
    """Write an error line (red, on the error stream)."""
    line = f"Write-Error: {message}"
    if USE_COLOR:
        print(f"{ANSI_COLORS['red']}{line}{ANSI_RESET}", file=sys.stderr, flush=True)
    else:
        print(line, file=sys.stderr, flush=True)


def write_warning(message: str) -> None:
    """Write a warning line (yellow, 'WARNING: ' prefix)."""
    print_color(f"WARNING: {message}", "yellow")


def fail(message: str, exit_code: int = 1) -> None:
    """Write an error followed by a controlled exit."""
    write_error(message)
    raise SystemExit(exit_code)


def read_input(prompt: str) -> str:
    """Read a line, showing the prompt followed by ': '."""
    try:
        return input(f"{prompt}: ")
    except EOFError:
        say()
        raise SystemExit(1)
    except KeyboardInterrupt:
        say()
        raise SystemExit(130)


def pause(prompt: str = "\nPress Enter to exit...") -> None:
    """Wait for the user so the console window does not close immediately."""
    try:
        input(prompt)
    except (EOFError, KeyboardInterrupt):
        say()


def is_yes(value: str) -> bool:
    """Return True for a plain 'Y' answer (case-insensitive)."""
    return YES_RE.fullmatch(value.strip()) is not None


class RestartProcess(Exception):
    """Signals that the whole flow must start over."""


def request_restart() -> None:
    print_color("Resetting... Starting over.", "cyan")
    raise RestartProcess()
