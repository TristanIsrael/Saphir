"""Export the final DAT ODT to PDF, refreshing the TOC via UNO.

This is the ODT -> PDF step of the DAT (Dossier d'Architecture
Technique) build pipeline. It takes the final ODT produced by
``odt_fixup.py`` and produces the PDF report:

Usage (from the repository root)::

    python3 docs/certification/build/export_pdf.py <input_odt> <output_pdf>

Strategy
--------
Primary (UNO): an isolated LibreOffice instance is started
headless with a UNO socket listener on a free 127.0.0.1 port and a
dedicated user profile under the output directory
(``<output dir>/lo-profile``). A small client script
(``export_pdf_uno_client.py``) is then executed under the *resolved*
UNO interpreter: ``/usr/bin/python3`` on Linux (the system
interpreter with the ``uno`` module) and LibreOffice's bundled
``Python.framework`` Python on macOS (there is no system
``python3-uno`` package there); ``DAT_UNO_PYTHON`` overrides both.
The client connects to the listener, loads the ODT hidden, refreshes
every ``DocumentIndex`` (this rebuilds the protected TOC field from
the literal heading numbers), exports the PDF with the
``writer_pdf_Export`` filter, and closes the document. The
orchestrator terminates the LibreOffice instance in a ``finally``
block, so no zombie process survives a failure.

The fresh profile is seeded with a static font-substitution table
(``profile-seed/registrymodifications.xcu``: Calibri -> Carlito,
Calibri Light -> Carlito, Cambria -> Caladea, Consolas -> Cousine).
macOS has no fontconfig aliasing, so LibreOffice needs the explicit
table; on Linux it makes explicit what fontconfig already does
(rendering is unchanged -- the same fonts are embedded).

Fallback: if the UNO path fails for any reason (no ``uno`` module,
LibreOffice unreachable, export error), a plain
``soffice --headless --convert-to pdf`` run with the same isolated
profile produces the PDF. In that case the TOC field is NOT
refreshed (it stays empty); the report says so and tells the user
to open the ODT in the GUI and update the index. The build does not
fail.

The report always states which path was used, the output path and
the PDF page count (counted from the ``/Type /Page`` objects).

SEC-104 trust boundary: the input ODT, the output path and the
LibreOffice profile location are trusted internal pipeline
artifacts. All subprocesses use argument lists (never a shell); the
only network activity is the loopback UNO socket on 127.0.0.1; no
other network access; stdlib only (the separate UNO client adds the
``uno`` module, which is part of the system LibreOffice binding).
"""

import glob
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

# Interpreter that runs the UNO client, per platform:
# - Linux (and other Unix): /usr/bin/python3 -- the system Python that
#   ships the "uno" module with the distro LibreOffice packages.
# - macOS: LibreOffice bundles its own Python (Python.framework) which
#   is the only interpreter with the "uno" module (there is no system
#   python3-uno package on macOS).
# DAT_UNO_PYTHON (an existing file) overrides the resolution.
UNO_PYTHON_ENV = "DAT_UNO_PYTHON"
DEFAULT_UNO_PYTHON = "/usr/bin/python3"

# Standard LibreOffice locations on macOS (/Applications and the
# Homebrew Caskroom staging directory).
DARWIN_PYTHON_GLOBS = (
    (
        "/Applications/LibreOffice.app/Contents/Frameworks/"
        "Python.framework/Versions/*/bin/python3"
    ),
    (
        "/opt/homebrew/Caskroom/libreoffice/*/LibreOffice.app/Contents/"
        "Frameworks/Python.framework/Versions/*/bin/python3"
    ),
)
DARWIN_SOFFICE_GLOBS = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/opt/homebrew/Caskroom/libreoffice/*/LibreOffice.app/Contents/MacOS/soffice",
)

# Static font-substitution seed applied to every fresh profile
# (Calibri/Calibri Light -> Carlito, Cambria -> Caladea,
# Consolas -> Cousine, always on).
FONT_SEED = (
    Path(__file__).resolve().parent / "profile-seed" / "registrymodifications.xcu"
)
CLIENT = Path(__file__).resolve().parent / "export_pdf_uno_client.py"
SOFFICE_TIMEOUT = 300  # seconds for the whole UNO round-trip
PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")


class Failure(Exception):
    """Hard export failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


def _darwin_globs(patterns) -> list:
    """Sorted union of the macOS-specific globs (stdlib only)."""
    found = []
    for pattern in patterns:
        found.extend(sorted(glob.glob(pattern)))
    return found


def _framework_version(path: str) -> tuple:
    """Python.framework version of a bundled interpreter path.

    Extracted from the ``Versions/<ver>/bin/python3`` suffix so that
    candidates from either location can be ordered; unparsable paths
    sort first (lowest).
    """
    m = re.search(r"Versions/([^/]+)/bin/python3$", path)
    if m is None:
        return ()
    return tuple(int(part) for part in m.group(1).split(".") if part.isdigit())


def resolve_uno_python(platform=None, env=None, candidates=None) -> str:
    """Resolve the interpreter that runs the UNO client.

    Pure function of its arguments (defaults read the real machine,
    for standalone use):

    - ``DAT_UNO_PYTHON`` in ``env`` wins; it must be an existing file.
    - darwin: the LibreOffice-bundled Python.framework interpreter --
      the highest version among ``candidates`` (either standard
      location).
    - other platforms: the system default, unchanged.
    """
    if platform is None:
        platform = sys.platform
    if env is None:
        env = os.environ
    override = env.get(UNO_PYTHON_ENV)
    if override:
        if not os.path.isfile(override):
            raise Failure(
                f"{UNO_PYTHON_ENV} is set to {override!r}, "
                "which is not an existing file"
            )
        return override
    if platform == "darwin":
        if candidates is None:
            candidates = _darwin_globs(DARWIN_PYTHON_GLOBS)
        if not candidates:
            raise Failure(
                "no LibreOffice Python.framework interpreter found on "
                "this Mac (probed: " + "; ".join(DARWIN_PYTHON_GLOBS) + ")"
            )
        return max(candidates, key=lambda p: (_framework_version(p), p))
    return DEFAULT_UNO_PYTHON


def find_uno_python() -> str:
    """Resolve the UNO interpreter and validate it (glue).

    The resolved interpreter must be able to ``import uno``
    (arg-list subprocess, never a shell); a non-zero exit raises
    Failure listing the resolved path and, on darwin, the candidates
    that were probed.
    """
    platform = sys.platform
    candidates = _darwin_globs(DARWIN_PYTHON_GLOBS) if platform == "darwin" else []
    python = resolve_uno_python(platform, os.environ, candidates)
    try:
        check = subprocess.run(
            [python, "-c", "import uno"], capture_output=True, check=False
        )
    except OSError as exc:
        raise Failure(f"UNO interpreter not found: {python} ({exc})") from exc
    if check.returncode != 0:
        detail = (check.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        message = f"UNO interpreter cannot import uno: {python}"
        if detail:
            message += f" ({detail[-1]})"
        if platform == "darwin":
            message += (
                " [candidates probed: "
                + (", ".join(candidates) if candidates else "none")
                + "]"
            )
        raise Failure(message)
    return python


def select_soffice(on_path: str | None, platform: str, candidates: list) -> str:
    """Pure soffice selection: PATH first, then (darwin only) the
    standard LibreOffice locations, in the given order."""
    if on_path:
        return on_path
    if platform == "darwin":
        for cand in candidates:
            if os.path.isfile(cand):
                return cand
        raise Failure(
            "soffice not found on PATH or in the standard LibreOffice "
            "locations (probed: " + "; ".join(DARWIN_SOFFICE_GLOBS) + ")"
        )
    # Non-darwin legacy behavior: keep the bare name so the OS error
    # surfaces at launch time, exactly as before.
    return "soffice"


def find_soffice() -> str:
    on_path = shutil.which("soffice")
    if sys.platform != "darwin":
        return select_soffice(on_path, sys.platform, [])
    return select_soffice(on_path, "darwin", _darwin_globs(DARWIN_SOFFICE_GLOBS))


def find_free_port() -> int:
    """Reserve a free TCP port on 127.0.0.1 (released on close)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pdf_page_count(path: Path) -> int:
    data = path.read_bytes()
    return len(PAGE_RE.findall(data))


def _terminate(proc: subprocess.Popen) -> None:
    """Kill the whole soffice process group (wrapper + soffice.bin).

    The ``soffice`` launcher spawns the actual server (``soffice.bin``)
    as a child; killing only the launcher would leave a zombie server
    holding the profile lock. Launching with ``start_new_session=True``
    puts the launcher at the head of its own process group, so
    ``killpg`` takes down the whole tree.
    """
    if proc is None:
        return
    try:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001, S110 - best-effort reap after SIGKILL
        pass


def apply_font_seed(profile_dir, seed) -> bool:
    """Copy the font-substitution seed into a fresh profile.

    Creates ``<profile>/user/registrymodifications.xcu`` from the
    seed file. Pure with respect to the given paths (unit-testable
    with fake directories); returns True when the seed was applied.
    """
    if not Path(seed).is_file():
        return False
    user = Path(profile_dir) / "user"
    user.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, user / "registrymodifications.xcu")
    return True


def profile_url(profile_dir: Path) -> str:
    """Fresh, isolated user profile (a stale lock would break startup).

    The committed font seed (see the module docstring) is applied to
    every profile, on every platform.
    """
    if profile_dir.exists():
        shutil.rmtree(profile_dir, ignore_errors=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    apply_font_seed(profile_dir, FONT_SEED)
    return "file://" + urllib.request.pathname2url(str(profile_dir))


def run_uno(odt: Path, output: Path, profile: Path, soffice: str) -> dict:
    """Start an isolated soffice, run the UNO client, always kill it.

    Returns the client's JSON result dict. Raises Failure on error.
    """
    uno_python = find_uno_python()
    port = find_free_port()
    accept = f"socket,host=127.0.0.1,port={port};urp;"
    profile_uri = profile_url(profile)
    # soffice's stderr goes to a log file (fd passed to the child; the
    # child keeps its own duplicate, so closing ours here is safe).
    log_fd = os.open(
        profile / "soffice.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644
    )
    proc = subprocess.Popen(
        [
            soffice,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={profile_uri}",
            f"--accept={accept}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=log_fd,
        start_new_session=True,
    )
    os.close(log_fd)
    try:
        if proc.poll() is not None:
            raise Failure(
                "LibreOffice exited before accepting connections" + _tail_log(profile)
            )
        try:
            res = subprocess.run(
                [
                    uno_python,
                    str(CLIENT),
                    str(odt),
                    str(port),
                    str(output),
                ],
                capture_output=True,
                check=False,
                text=True,
                timeout=SOFFICE_TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            raise Failure(
                f"UNO client timed out after {SOFFICE_TIMEOUT}s"
                + (f": {exc.stderr[-400:]}" if exc.stderr else "")
                + _tail_log(profile)
            ) from exc
        if res.returncode != 0:
            detail = (
                res.stderr.strip().splitlines()[-1]
                if res.stderr.strip()
                else f"exit {res.returncode}"
            )
            raise Failure(f"UNO client failed: {detail}" + _tail_log(profile))
        try:
            return json.loads(res.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise Failure(f"UNO client returned no JSON: {res.stdout!r}") from exc
    finally:
        _terminate(proc)


def log_path(profile: Path) -> Path:
    return profile / "soffice.log"


def _tail_log(profile: Path, max_chars: int = 400) -> str:
    """Tail of the soffice stderr log, for failure diagnostics."""
    path = log_path(profile)
    try:
        data = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if not data:
        return ""
    return " | soffice: " + data[-max_chars:]


def run_fallback(odt: Path, output: Path, profile: Path, soffice: str) -> None:
    """Plain headless conversion (no TOC refresh)."""
    out_dir = output.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            soffice,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={profile_url(profile)}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(odt),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        _out, err = proc.communicate(timeout=SOFFICE_TIMEOUT)
    except subprocess.TimeoutExpired:
        _terminate(proc)
        raise Failure(
            f"soffice --convert-to timed out after {SOFFICE_TIMEOUT}s"
        ) from None
    if proc.returncode != 0:
        text = err.decode("utf-8", "replace").strip()
        raise Failure(
            "soffice --convert-to failed"
            + (f": {text.splitlines()[-1]}" if text else f" (exit {proc.returncode})")
        )
    produced = out_dir / (odt.stem + ".pdf")
    if not produced.is_file():
        raise Failure(f"conversion did not produce {produced}")
    if produced != output:
        produced.replace(output)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: export_pdf.py <input_odt> <output_pdf>", file=sys.stderr)
        return 2
    odt, output = (Path(a) for a in sys.argv[1:3])
    if not odt.is_file():
        print(f"error: input ODT not found: {odt}", file=sys.stderr)
        return 1
    # Absolute paths: the profile is passed to LibreOffice as a
    # file:// URL, where a relative path is invalid.
    odt, output = odt.resolve(), output.resolve()
    soffice = find_soffice()
    output.parent.mkdir(parents=True, exist_ok=True)
    base_profile = output.parent / "lo-profile"

    print("=" * 64)
    print("DAT PDF export report")
    print("=" * 64)
    print(f"Input:  {odt}")
    print(f"Output: {output}")

    path_used = None
    try:
        try:
            result = run_uno(odt, output, base_profile, soffice)
            path_used = "UNO (TOC refreshed)"
            toc_entries = result.get("toc_entries")
            if output.is_file():
                pages = pdf_page_count(output)
                print(f"Path used: {path_used}")
                print(f"  TOC entries after refresh: {toc_entries}")
                print(f"  PDF pages: {pages}")
                print()
                print("OK: PDF exported (TOC refreshed)")
                return 0
            raise Failure("UNO client succeeded but the PDF is missing")
        except Failure as exc:
            print(f"UNO path failed: {exc}", file=sys.stderr)
            print(
                "Falling back to plain headless conversion (TOC NOT refreshed).",
                file=sys.stderr,
            )
            run_fallback(odt, output, base_profile / "fallback", soffice)
            path_used = "headless --convert-to (fallback)"
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not output.is_file():
        print(f"error: output PDF missing: {output}", file=sys.stderr)
        return 1
    pages = pdf_page_count(output)
    print(f"Path used: {path_used}")
    print("  WARNING: TOC NOT refreshed (open the ODT in the GUI and")
    print("           update the index to fill the table of contents).")
    print(f"  PDF pages: {pages}")
    print()
    print("OK: PDF exported (fallback)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
