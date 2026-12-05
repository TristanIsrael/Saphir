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
(``export_pdf_uno_client.py``) is then executed *explicitly under
``/usr/bin/python3``* -- the only interpreter with the ``uno``
module -- which connects to the listener, loads the ODT hidden,
refreshes every ``DocumentIndex`` (this rebuilds the protected TOC
field from the literal heading numbers), exports the PDF with the
``writer_pdf_Export`` filter, and closes the document. The
orchestrator terminates the LibreOffice instance in a ``finally``
block, so no zombie process survives a failure.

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

# The only interpreter on this system with the LibreOffice "uno"
# module (system Python 3.12; the pipeline's other interpreters do
# not ship it).
UNO_PYTHON = "/usr/bin/python3"
CLIENT = Path(__file__).resolve().parent / "export_pdf_uno_client.py"
SOFFICE_TIMEOUT = 300  # seconds for the whole UNO round-trip
PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")


class Failure(Exception):
    """Hard export failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


def find_soffice() -> str:
    return shutil.which("soffice") or "soffice"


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


def profile_url(profile_dir: Path) -> str:
    """Fresh, isolated user profile (a stale lock would break startup)."""
    if profile_dir.exists():
        shutil.rmtree(profile_dir, ignore_errors=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    return "file://" + urllib.request.pathname2url(str(profile_dir))


def run_uno(odt: Path, output: Path, profile: Path, soffice: str) -> dict:
    """Start an isolated soffice, run the UNO client, always kill it.

    Returns the client's JSON result dict. Raises Failure on error.
    """
    if not Path(UNO_PYTHON).is_file():
        raise Failure(f"UNO interpreter not found: {UNO_PYTHON}")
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
                    UNO_PYTHON,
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
