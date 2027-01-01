"""Local KCC CLI engine: discovery, capability probing and execution."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .kcc_command import CompatibilityIssue, KCCCommand, KCCCommandBuilder
from .kcc_config import ConversionConfig
from .kcc_formats import output_extensions_for
from .kcc_input import natural_sort_key

KCC_MIN_VERSION = "13.0.4"

_FLAG_RE = re.compile(r"(?<![\w-])(--?[A-Za-z0-9][A-Za-z0-9-]*)")
_VERSION_TEXT_RE = re.compile(
    r"(?:Kindle\s+Comic\s+Converter|KCC|kcc-c2e)[^\d\n]{0,30}v?(\d+\.\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_VERSION_FILE_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")

_CAPABILITIES_CACHE: Dict[Tuple[Any, ...], "KCCCapabilities"] = {}


class KCCConversionError(Exception):
    """Raised when KCC cannot be started or fails to convert a volume."""

    def __init__(
        self,
        message: str,
        returncode: Optional[int] = None,
        log_lines: Optional[Sequence[str]] = None,
    ) -> None:
        self.returncode = returncode
        self.log_lines = list(log_lines or [])
        self.log_tail = "\n".join(self.log_lines[-20:])
        full_message = message
        if self.log_tail:
            full_message = f"{message}\nLast KCC log lines:\n{self.log_tail}"
        super().__init__(full_message)


def version_tuple(version: Optional[str]) -> Tuple[int, int, int]:
    """Convert a version string into a comparable 3-tuple."""
    if not version:
        return (0, 0, 0)
    numbers = [int(part) for part in re.findall(r"\d+", version)[:3]]
    while len(numbers) < 3:
        numbers.append(0)
    return tuple(numbers)  # type: ignore[return-value]


def version_at_least(version: Optional[str], minimum: str) -> bool:
    return version_tuple(version) >= version_tuple(minimum)


def parse_supported_flags(help_text: str) -> Set[str]:
    """Extract CLI flags from KCC's ``--help`` output."""
    return set(_FLAG_RE.findall(help_text or ""))


def _version_from_text(text: str) -> Optional[str]:
    match = _VERSION_TEXT_RE.search(text or "")
    if match:
        return match.group(1)
    return None


def _version_from_filename(path: Optional[Path]) -> Optional[str]:
    if path is None:
        return None
    match = _VERSION_FILE_RE.search(Path(path).name)
    if not match:
        return None
    parts = [match.group(1), match.group(2)]
    if match.group(3):
        parts.append(match.group(3))
    else:
        parts.append("0")
    return ".".join(parts)


def _python_module_available() -> bool:
    try:
        return importlib.util.find_spec("kindlecomicconverter.comic2ebook") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def command_prefix_for(executable: Path) -> List[str]:
    """Return the argv prefix needed to invoke a KCC executable/script."""
    executable = Path(executable)
    suffix = executable.suffix.lower()
    if suffix in {".py", ".pyw"}:
        return [sys.executable, str(executable)]
    if executable.name.lower() in {"python", "python.exe", "python3", "python3.exe"}:
        if _python_module_available():
            return [str(executable), "-m", "kindlecomicconverter.comic2ebook"]
    return [str(executable)]


@dataclass
class KCCCapabilities:
    """Capabilities discovered from a KCC CLI executable."""

    executable: Optional[Path] = None
    version: Optional[str] = None
    supported_flags: Set[str] = field(default_factory=set)
    help_text: str = ""
    error: Optional[str] = None

    def __post_init__(self) -> None:
        if self.executable is not None:
            self.executable = Path(self.executable)
        if self.help_text and not self.supported_flags:
            self.supported_flags = parse_supported_flags(self.help_text)
        if self.version is None and self.executable is not None:
            self.version = _version_from_text(self.help_text) or _version_from_filename(
                self.executable
            )

    @property
    def version_tuple(self) -> Tuple[int, int, int]:
        """Return the detected version as a comparable tuple."""
        return version_tuple(self.version)

    def supports(self, flag: str) -> bool:
        if self.error:
            return False
        return flag in self.supported_flags

    @classmethod
    def discover(
        cls,
        executable: Path,
        runner: Optional[Callable[[Sequence[str], float], Tuple[int, str]]] = None,
        use_cache: bool = True,
        timeout: float = 20.0,
    ) -> "KCCCapabilities":
        """Probe ``--help`` and return the detected capabilities."""
        return detect_capabilities(
            executable, runner=runner, use_cache=use_cache, timeout=timeout
        )

    @classmethod
    def from_help(
        cls,
        executable: Optional[Path],
        help_text: str,
        version: Optional[str] = None,
    ) -> "KCCCapabilities":
        detected_version = version or _version_from_text(help_text)
        if detected_version is None and executable is not None:
            detected_version = _version_from_filename(executable)
        return cls(
            executable=executable,
            version=detected_version,
            supported_flags=parse_supported_flags(help_text),
            help_text=help_text,
        )


def clear_capabilities_cache() -> None:
    """Clear the in-memory capabilities cache (mainly for tests)."""
    _CAPABILITIES_CACHE.clear()


def _default_runner(argv: Sequence[str], timeout: float) -> Tuple[int, str]:
    result = subprocess.run(
        list(argv),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return result.returncode, result.stdout or ""


def detect_capabilities(
    executable: Path,
    runner: Optional[Callable[[Sequence[str], float], Tuple[int, str]]] = None,
    use_cache: bool = True,
    timeout: float = 20.0,
) -> KCCCapabilities:
    """Probe ``--help`` to obtain the version/flags supported by KCC."""
    executable = Path(executable)
    resolved_runner = runner or _default_runner
    cache_key: Tuple[Any, ...] = (str(executable), id(resolved_runner))
    try:
        stat = executable.stat()
        cache_key += (stat.st_mtime_ns, stat.st_size)
    except OSError:
        cache_key += (None, None)
    if use_cache and cache_key in _CAPABILITIES_CACHE:
        return _CAPABILITIES_CACHE[cache_key]

    prefix = command_prefix_for(executable)
    output = ""
    returncode = 1
    last_error: Optional[str] = None
    for help_flag in ("--help", "-h"):
        try:
            returncode, output = resolved_runner([*prefix, help_flag], timeout)
        except subprocess.TimeoutExpired:
            last_error = f"timed out running KCC {help_flag}"
            continue
        except OSError as exc:
            last_error = f"could not run '{executable}': {exc}"
            break
        except Exception as exc:  # defensive: keep the flow controlled
            last_error = f"failed to query KCC: {exc}"
            break
        if returncode == 0 and output.strip():
            break

    if returncode != 0 or not output.strip():
        detail = (output or "").strip().splitlines()
        reason = last_error or (
            detail[-1] if detail else f"return code {returncode}"
        )
        caps = KCCCapabilities(
            executable=executable,
            version=_version_from_filename(executable),
            help_text=output,
            error=f"could not obtain the KCC flag list: {reason}",
        )
    else:
        caps = KCCCapabilities.from_help(executable, output)
        if not caps.supported_flags:
            caps.error = "KCC returned no flags in --help"

    if use_cache:
        _CAPABILITIES_CACHE[cache_key] = caps
    return caps


def _remove_tree(path: Path) -> None:
    def _onerror(func, target, _exc_info):
        try:
            os.chmod(target, 0o700)
            func(target)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=_onerror)


class KCCEngine:
    """Run KCC locally with an isolated temporary workspace."""

    def __init__(
        self,
        executable: Optional[Path] = None,
        capabilities: Optional[KCCCapabilities] = None,
        timeout: float = 1800,
        popen_factory: Optional[Callable[..., Any]] = None,
        runner: Optional[Callable[[Sequence[str], float], Tuple[int, str]]] = None,
        use_cache: bool = True,
    ) -> None:
        self._executable = Path(executable) if executable is not None else None
        self._capabilities = capabilities
        self.timeout = timeout
        self._popen_factory = popen_factory
        self._runner = runner
        self._use_cache = use_cache

    @property
    def executable(self) -> Optional[Path]:
        if self._executable is None:
            from .dependencies import find_kcc_cli

            found = find_kcc_cli()
            if found is not None:
                self._executable = found
        return self._executable

    def capabilities(self, force: bool = False) -> KCCCapabilities:
        if self._capabilities is not None and not force:
            return self._capabilities
        executable = self.executable
        if executable is None:
            caps = KCCCapabilities(error="KCC CLI not found")
        else:
            caps = detect_capabilities(
                executable,
                runner=self._runner,
                use_cache=self._use_cache and not force,
            )
        self._capabilities = caps
        return caps

    def check_compatibility(
        self,
        config: ConversionConfig,
        title: str = "",
        author: str = "",
    ) -> List[CompatibilityIssue]:
        """Return blocking compatibility issues for the active config."""
        caps = self.capabilities()
        if caps.error:
            return [
                CompatibilityIssue(
                    option="KCC",
                    value=str(caps.executable or ""),
                    flag="--help",
                    reason=caps.error,
                )
            ]
        issues: List[CompatibilityIssue] = []
        if caps.version and not version_at_least(caps.version, KCC_MIN_VERSION):
            issues.append(
                CompatibilityIssue(
                    option="KCC",
                    value=caps.version,
                    flag=f">= {KCC_MIN_VERSION}",
                    reason=(
                        f"version {caps.version} is older than the minimum "
                        f"version {KCC_MIN_VERSION}; update KCC"
                    ),
                )
            )
        builder = KCCCommandBuilder(config, caps)
        builder.set_title(title or "title")
        builder.set_author(author or "author")
        command = builder.apply_all()
        issues.extend(command.incompatibilities)
        return issues

    @staticmethod
    def _monitor_progress(
        work_temp: Path,
        kcc_out: Path,
        total_pages: int,
        expected_extensions: Sequence[str],
        stop_event: threading.Event,
        callback: Callable[[float, str], None],
    ) -> None:
        """Translate KCC temp files and stage markers into live progress."""
        started = time.monotonic()
        last_percent = 0.0
        last_status = ""
        max_processed = 0
        max_mobi_pages = 0
        saw_kcc = False
        extensions = tuple(ext.lower() for ext in expected_extensions)

        while not stop_event.wait(0.12):
            elapsed = time.monotonic() - started
            percent = 0.0
            status = "Starting KCC..."
            output_ready = False
            try:
                if kcc_out.is_dir():
                    for item in kcc_out.rglob("*"):
                        if not item.is_file():
                            continue
                        name = item.name.lower()
                        if extensions and any(
                            name.endswith(ext) for ext in extensions
                        ):
                            output_ready = True
                            break
            except OSError:
                output_ready = False

            if output_ready:
                percent = 97.0
                status = "Finalizing output..."
            else:
                try:
                    entries = list(work_temp.iterdir())
                except OSError:
                    entries = []
                kcc_dirs = [
                    entry
                    for entry in entries
                    if entry.is_dir() and entry.name.startswith("KCC-")
                ]
                mbp_dirs = [
                    entry
                    for entry in entries
                    if entry.is_dir() and entry.name.startswith("mbp_")
                ]
                mbt_img_files = [
                    entry
                    for entry in entries
                    if entry.is_file()
                    and entry.name.startswith("mbt")
                    and "_Img" in entry.name
                    and entry.name.endswith(".tmp")
                ]

                if mbt_img_files or mbp_dirs:
                    max_mobi_pages = max(
                        max_mobi_pages, len(mbt_img_files)
                    )
                    frac = 0.0
                    if total_pages > 0:
                        frac = min(
                            1.0, max_mobi_pages / float(total_pages)
                        )
                    if max_mobi_pages > 0:
                        percent = 55.0 + 37.0 * frac
                        if total_pages > 0:
                            shown = min(max_mobi_pages, total_pages)
                            status = f"Building MOBI ({shown}/{total_pages})"
                        else:
                            status = f"Building MOBI ({max_mobi_pages})"
                    else:
                        percent = 50.0
                        status = "Building MOBI..."
                elif kcc_dirs:
                    saw_kcc = True
                    processed = 0
                    image_dir = kcc_dirs[0] / "OEBPS" / "Images"
                    try:
                        if image_dir.is_dir():
                            for item in image_dir.iterdir():
                                if item.is_file() and "-kcc-x" in item.name:
                                    processed += 1
                            if (
                                image_dir / "cover.jpg"
                            ).is_file() and total_pages > 0:
                                processed = max(processed, total_pages)
                    except OSError:
                        pass
                    max_processed = max(max_processed, processed)
                    frac = 0.0
                    if total_pages > 0:
                        frac = min(
                            1.0, max_processed / float(total_pages)
                        )
                    if max_processed > 0:
                        percent = 14.0 + 26.0 * frac
                        if total_pages > 0:
                            shown = min(max_processed, total_pages)
                            status = (
                                f"Processing images ({shown}/{total_pages})"
                            )
                        else:
                            status = f"Processing images ({max_processed})"
                    else:
                        percent = 12.0
                        status = "Preparing images..."
                elif saw_kcc:
                    percent = 46.0
                    status = "Building EPUB..."
                else:
                    percent = min(10.0, 1.0 + elapsed * 3.0)
                    status = "Starting KCC..."

            percent = max(last_percent, min(99.0, percent))
            if (
                round(percent, 1) != round(last_percent, 1)
                or status != last_status
            ):
                last_percent = percent
                last_status = status
                try:
                    callback(percent, status)
                except Exception:
                    pass

    def convert(
        self,
        volume_dir: Path,
        title: str,
        author: str,
        command: KCCCommand,
        output_dir: Path,
        output_name: Optional[str] = None,
        log_callback: Optional[Callable[[str], None]] = None,
        timeout: Optional[float] = None,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        total_pages: int = 0,
    ) -> List[Path]:
        """Convert one prepared volume directory using KCC CLI."""
        if command.incompatibilities:
            details = "; ".join(
                issue.message() for issue in command.incompatibilities
            )
            raise KCCConversionError(
                f"Conversion blocked by incompatibilities: {details}"
            )
        executable = self.executable
        if executable is None:
            raise KCCConversionError("KCC CLI not found.")
        output_dir = Path(output_dir)
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise KCCConversionError(
                f"Could not create output folder '{output_dir}': {exc}"
            ) from exc

        timeout_value = self.timeout if timeout is None else timeout
        temp_root = Path(tempfile.mkdtemp(prefix="manga_kcc_"))
        log_lines: List[str] = []
        progress_stop = threading.Event()
        monitor_thread: Optional[threading.Thread] = None

        def _stop_progress_monitor() -> None:
            progress_stop.set()
            if monitor_thread is not None and monitor_thread.is_alive():
                monitor_thread.join(timeout=2.0)

        try:
            work_temp = temp_root / "tmp"
            kcc_out = temp_root / "out"
            work_temp.mkdir()
            kcc_out.mkdir()

            env = os.environ.copy()
            env["TMP"] = str(work_temp)
            env["TEMP"] = str(work_temp)
            env["TMPDIR"] = str(work_temp)

            resolved_title = title or command.title
            resolved_author = author or command.author
            argv = [
                *command_prefix_for(executable),
                str(Path(volume_dir)),
                "-o",
                str(kcc_out),
                "-p",
                command.profile,
                "-f",
                command.output_format,
                "-t",
                resolved_title,
                "-a",
                resolved_author,
                *command.args,
            ]
            popen = self._popen_factory or subprocess.Popen
            try:
                process = popen(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(temp_root),
                    env=env,
                )
            except OSError as exc:
                raise KCCConversionError(
                    f"Could not run KCC '{executable}': {exc}"
                ) from exc

            if progress_callback is not None:
                try:
                    expected_extensions = output_extensions_for(
                        command.output_format
                    )
                except ValueError:
                    expected_extensions = ()
                try:
                    progress_callback(0.0, "Starting KCC...")
                except Exception:
                    pass
                monitor_thread = threading.Thread(
                    target=self._monitor_progress,
                    args=(
                        work_temp,
                        kcc_out,
                        total_pages,
                        expected_extensions,
                        progress_stop,
                        progress_callback,
                    ),
                    daemon=True,
                )
                monitor_thread.start()

            def _reader() -> None:
                stream = getattr(process, "stdout", None)
                if stream is None:
                    return
                try:
                    for raw_line in stream:
                        line = (
                            raw_line.decode("utf-8", "replace")
                            if isinstance(raw_line, bytes)
                            else str(raw_line)
                        ).rstrip("\r\n")
                        log_lines.append(line)
                        if log_callback is not None:
                            try:
                                log_callback(line)
                            except Exception:
                                pass
                except Exception:
                    pass

            reader_thread = threading.Thread(target=_reader, daemon=True)
            reader_thread.start()
            try:
                returncode = process.wait(timeout=timeout_value)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except Exception:
                    pass
                try:
                    process.wait(timeout=5)
                except Exception:
                    pass
                reader_thread.join(timeout=5)
                _stop_progress_monitor()
                raise KCCConversionError(
                    f"Timeout exceeded ({timeout_value:g}s) while converting with KCC.",
                    returncode=None,
                    log_lines=log_lines,
                )
            reader_thread.join(timeout=5)
            _stop_progress_monitor()

            final_code = getattr(process, "returncode", None)
            if final_code is None:
                final_code = returncode
            if final_code is None:
                final_code = 0
            if final_code != 0:
                raise KCCConversionError(
                    f"KCC returned error code {final_code}.",
                    returncode=int(final_code),
                    log_lines=log_lines,
                )

            outputs = self._discover_outputs(kcc_out, command.output_format)
            if not outputs:
                raise KCCConversionError(
                    "KCC did not generate any output file.",
                    returncode=int(final_code),
                    log_lines=log_lines,
                )
            return self._deliver_outputs(outputs, output_dir, output_name)
        finally:
            _stop_progress_monitor()
            _remove_tree(temp_root)

    @staticmethod
    def _discover_outputs(kcc_out: Path, output_format: str) -> List[Path]:
        try:
            extensions = output_extensions_for(output_format)
        except ValueError:
            extensions = (".mobi", ".epub", ".kepub.epub", ".cbz", ".kfx")
        found: List[Path] = []
        if not kcc_out.exists():
            return found
        for item in kcc_out.rglob("*"):
            if not item.is_file():
                continue
            name = item.name
            if name.startswith(".") or name.startswith("~$"):
                continue
            lowered = name.lower()
            if any(lowered.endswith(ext) for ext in extensions):
                found.append(item)
        found.sort(key=lambda path: (natural_sort_key(path.name), str(path)))
        return found

    @staticmethod
    def _deliver_outputs(
        outputs: Sequence[Path],
        output_dir: Path,
        output_name: Optional[str],
    ) -> List[Path]:
        output_dir = Path(output_dir)
        destinations: List[Path] = []
        if output_name:
            name = Path(output_name).name
            if not Path(name).suffix:
                name = f"{name}{outputs[0].suffix}"
            if len(outputs) == 1:
                destinations = [output_dir / name]
            else:
                lowered = name.lower()
                if lowered.endswith(".kepub.epub"):
                    suffix = ".kepub.epub"
                    stem = name[: -len(suffix)]
                else:
                    suffix = Path(name).suffix
                    stem = name[: -len(suffix)] if suffix else name
                destinations = [output_dir / name]
                for index in range(2, len(outputs) + 1):
                    destinations.append(
                        output_dir / f"{stem} ({index}){suffix}"
                    )
        else:
            destinations = [output_dir / source.name for source in outputs]

        moved: List[Path] = []
        try:
            for source, destination in zip(outputs, destinations):
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    destination.unlink()
                shutil.move(str(source), str(destination))
                moved.append(destination)
        except Exception as exc:
            for path in moved:
                try:
                    path.unlink()
                except OSError:
                    pass
            raise KCCConversionError(
                f"Failed to move KCC output to '{output_dir}': {exc}"
            ) from exc
        return moved
