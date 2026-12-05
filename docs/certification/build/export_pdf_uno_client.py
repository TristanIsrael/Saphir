"""UNO client for the DAT PDF export (run under the resolved UNO
interpreter: the system ``/usr/bin/python3`` on Linux, the
LibreOffice-bundled ``Python.framework`` Python on macOS).

Invoked by ``export_pdf.py`` (the orchestrator) as::

    <uno-python> export_pdf_uno_client.py <odt> <port> <output_pdf>

It connects to the headless LibreOffice instance started by the
orchestrator (``--accept=socket,host=127.0.0.1,port=<port>;urp;``),
loads the ODT hidden, refreshes every document index -- this
rebuilds the protected TOC field from the document outline, whose
headings already carry the literal chapter numbers -- exports the
PDF with the ``writer_pdf_Export`` filter, and closes the document.

On success it prints one JSON line on stdout::

    {"ok": true, "toc_entries": 72}

and exits 0; on any failure it exits 1 with the reason on stderr.

Only the Python standard library plus the LibreOffice ``uno``
binding is used. On darwin the bindings live in the LibreOffice
application bundle (there is no system ``python3-uno`` package), so
before ``import uno`` the client prepends the bundle's Python
resource directory (``Contents/Resources/python-core``, or the
older ``Contents/Resources/python`` layout) to ``sys.path`` -- see
``bootstrap_uno_path``.
"""

import json
import os
import sys
import time
import urllib.request

# Standard LibreOffice application locations on macOS.
DARWIN_APP_DIRS = ("/Applications/LibreOffice.app",)
CASKROOM_APP_GLOB = "/opt/homebrew/Caskroom/libreoffice/*/LibreOffice.app"
# The bundle's Python resource directory: the current layout first,
# then the older one.
_PYTHON_RESOURCE_DIRS = (
    "Contents/Resources/python-core",
    "Contents/Resources/python",
)


def darwin_app_dirs():
    """Both standard macOS LibreOffice locations (Caskroom globbed)."""
    import glob

    dirs = list(DARWIN_APP_DIRS)
    dirs.extend(sorted(glob.glob(CASKROOM_APP_GLOB)))
    return dirs


def darwin_uno_paths(app_dirs):
    """Pure helper: sys.path entries that expose the bundled ``uno``.

    For the first existing LibreOffice app directory, returns the
    Python resource directories that actually exist (current layout
    ``python-core`` first, then the older ``python`` layout). Empty
    list when nothing is found (the subsequent ``import uno`` fails
    with a clear error, reported by the orchestrator).
    """
    for app in app_dirs:
        if not os.path.isdir(app):
            continue
        paths = []
        for res in _PYTHON_RESOURCE_DIRS:
            d = os.path.join(app, res)
            if os.path.isdir(d):
                paths.append(d)
        return paths
    return []


def bootstrap_uno_path(platform=None):
    """Glue: on darwin, prepend the bundled uno paths to sys.path."""
    if (platform or sys.platform) != "darwin":
        return
    for d in darwin_uno_paths(darwin_app_dirs()):
        if d not in sys.path:
            sys.path.insert(0, d)


def prop(name, value):
    from com.sun.star.beans import PropertyValue

    p = PropertyValue()
    p.Name = name
    p.Value = value
    return p


def resolve(port, attempts=60, delay=1.0):
    import uno

    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local
    )
    url = f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
    for _ in range(attempts):
        try:
            return resolver.resolve(url)
        except Exception:  # noqa: BLE001 - UNO bridge: dynamic exception types
            time.sleep(delay)
    raise RuntimeError(f"cannot connect to the UNO listener on port {port}")


def count_toc_entries(doc):
    """Count the headings that populate the TOC (one entry each).

    The DocumentIndex UNO object does not expose its entry count on
    this LibreOffice build, so count the source instead: a paragraph
    contributes one TOC entry exactly when it carries an outline
    level of 1 to 3 (the TOC levels). The outline level is used
    rather than the paragraph style because LibreOffice inlines the
    demoted front-matter heading styles on import and reports those
    paragraphs as "Heading 1" while their outline level stays 0 --
    so they are excluded, matching the TOC content.
    """
    n = 0
    enum = doc.getText().createEnumeration()
    while enum.hasMoreElements():
        el = enum.nextElement()
        if el.supportsService("com.sun.star.text.Paragraph"):
            try:
                outline = el.OutlineLevel
            except Exception:  # noqa: BLE001, S112 - skip if the query fails
                continue
            if outline in (1, 2, 3):
                n += 1
    return n


def main():
    if len(sys.argv) != 4:
        print(
            "usage: export_pdf_uno_client.py <odt> <port> <output_pdf>", file=sys.stderr
        )
        return 2
    odt, port, output = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    if not os.path.isfile(odt):
        print(f"input ODT not found: {odt}", file=sys.stderr)
        return 1

    # On darwin, expose the LibreOffice-bundled "uno" bindings before
    # the first import (a no-op elsewhere).
    bootstrap_uno_path()

    try:
        ctx = resolve(port)
    except Exception as exc:  # noqa: BLE001 - UNO bridge: dynamic exception types
        print(f"UNO resolve failed: {exc}", file=sys.stderr)
        return 1

    smgr = ctx.ServiceManager
    desktop = smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)

    doc = desktop.loadComponentFromURL(
        "file://" + urllib.request.pathname2url(os.path.abspath(odt)),
        "_blank",
        0,
        (prop("Hidden", True),),
    )
    if doc is None:
        print("could not load the ODT", file=sys.stderr)
        return 1
    try:
        # Refresh every document index (the protected TOC field).
        indexes = doc.getDocumentIndexes()
        toc_entries = 0
        for i in range(indexes.getCount()):
            index = indexes.getByIndex(i)
            index.refresh()
            if i == 0:
                try:
                    toc_entries = int(index.Count)
                except Exception:  # noqa: BLE001 - Count may be unavailable
                    toc_entries = count_toc_entries(doc)

        out_url = "file://" + urllib.request.pathname2url(os.path.abspath(output))
        doc.storeToURL(out_url, (prop("FilterName", "writer_pdf_Export"),))
        if not os.path.isfile(output):
            print(f"PDF export did not produce {output}", file=sys.stderr)
            return 1
    finally:
        try:
            doc.close(False)
        except Exception:  # noqa: BLE001, S110 - best-effort close on teardown
            pass

    print(json.dumps({"ok": True, "toc_entries": toc_entries}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
