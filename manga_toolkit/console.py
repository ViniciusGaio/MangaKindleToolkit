"""Console helpers shared by every part of the toolkit.

The organizer and the converter both talk to the user through this module so
the whole application has a single, consistent output style.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time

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


class ProgressBar:
    """Single-line 0-100% progress bar with elapsed time and current status.

    On a terminal the bar is redrawn in place. When the stream is redirected
    it falls back to occasional plain-text lines so logs stay readable.
    """

    SPINNER = "|/-\\"

    def __init__(
        self,
        stream=None,
        width: int = 28,
        tick_interval: float = 0.2,
    ) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._interactive = bool(
            getattr(self._stream, "isatty", lambda: False)()
        )
        self._max_width = max(8, int(width))
        self._tick_interval = max(0.05, float(tick_interval))
        self._lock = threading.RLock()
        self._percent = 0.0
        self._ceiling = 0.0
        self._status = "Starting..."
        self._start_time = time.monotonic()
        self._stop_event = threading.Event()
        self._thread = None
        self._started = False
        self._closed = False
        self._last_line_len = 0
        self._last_render_time = 0.0
        self._last_plain_key = None
        self._spinner_index = 0

    def start(self) -> None:
        """Show the initial 0% state and start the elapsed-time ticker."""
        with self._lock:
            if self._started or self._closed:
                return
            self._started = True
            self._start_time = time.monotonic()
            self._render(final=True)
        if self._interactive:
            self._thread = threading.Thread(
                target=self._tick_loop, daemon=True
            )
            self._thread.start()

    def update(
        self,
        percent: float | None = None,
        ceiling: float | None = None,
        status: str | None = None,
    ) -> None:
        """Update the displayed percent, smoothing ceiling and status text."""
        with self._lock:
            if self._closed:
                return
            if percent is not None:
                self._percent = max(
                    self._percent,
                    min(99.0, max(0.0, float(percent))),
                )
            if ceiling is not None:
                self._ceiling = min(
                    99.0, max(self._percent, float(ceiling))
                )
            elif self._ceiling < self._percent:
                self._ceiling = self._percent
            if status is not None:
                cleaned = " ".join(str(status).split())
                if cleaned:
                    self._status = cleaned
            if self._started:
                self._render()

    def finish(self, status: str = "Done") -> None:
        """Complete the bar at 100% and move to a new line."""
        self._close(100.0, status)

    def abort(self, status: str = "Stopped") -> None:
        """Stop the bar without reaching 100% and move to a new line."""
        self._close(None, status)

    def _close(self, percent: float | None, status: str) -> None:
        with self._lock:
            if self._closed:
                return
            if percent is not None:
                self._percent = percent
                self._ceiling = percent
            self._status = status
            self._stop_event.set()
            self._closed = True
            self._render(final=True)
            if self._interactive:
                self._stream.write("\n")
                self._stream.flush()
        thread = self._thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=1.0)

    def _tick_loop(self) -> None:
        while not self._stop_event.wait(self._tick_interval):
            with self._lock:
                if self._closed:
                    return
                if self._percent < self._ceiling:
                    gap = self._ceiling - self._percent
                    step = max(0.03, gap * 0.04)
                    self._percent = min(self._ceiling, self._percent + step)
                self._spinner_index += 1
                self._render()

    def _format_elapsed(self) -> str:
        total = int(max(0.0, time.monotonic() - self._start_time))
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours:d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def _render(self, final: bool = False) -> None:
        if not self._interactive:
            key = (int(self._percent // 10), self._status)
            if not final and key == self._last_plain_key:
                return
            self._last_plain_key = key
            line = self._build_line(width=self._max_width, spinner=False)
            print(line, file=self._stream, flush=True)
            return

        now = time.monotonic()
        if not final and (now - self._last_render_time) < 0.05:
            return
        self._last_render_time = now
        columns = shutil.get_terminal_size((100, 24)).columns
        width = max(8, min(self._max_width, columns - 32))
        line = self._build_line(width=width, spinner=not final)
        padding = " " * max(0, self._last_line_len - len(line))
        self._stream.write("\r" + line + padding)
        self._stream.flush()
        self._last_line_len = len(line)

    def _build_line(self, width: int, spinner: bool) -> str:
        percent = max(0.0, min(100.0, self._percent))
        filled = int(round(width * percent / 100.0))
        bar = "#" * filled + "-" * max(0, width - filled)
        percent_int = int(round(percent))
        spin = ""
        if spinner:
            spin = " " + self.SPINNER[self._spinner_index % len(self.SPINNER)]
        prefix = (
            f"[{bar}] {percent_int:3d}% | {self._format_elapsed()} |{spin} "
        )
        columns = (
            shutil.get_terminal_size((100, 24)).columns
            if self._interactive
            else 200
        )
        max_status = max(8, columns - len(prefix) - 1)
        status = self._status
        if len(status) > max_status:
            if max_status <= 3:
                status = status[:max_status]
            else:
                status = status[: max_status - 3].rstrip() + "..."
        return prefix + status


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
