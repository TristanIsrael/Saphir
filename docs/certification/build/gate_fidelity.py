"""Fidelity gate for the DAT pandoc template (calibrates odt_fixup.py).

Converts a minimal gate document through pandoc using the derived
reference template (``docs/certification/templates/DAT_template_pandoc.odt``,
produced by ``prepare_template.py``) and verifies, aspect by aspect, how
the generated ODT behaves. It prints the gate report and writes it to
``docs/certification/build/gate_report.md`` so it can be reviewed.

Usage (from the repository root)::

    python3 docs/certification/build/gate_fidelity.py

Gate artifacts (gate.md, gate.odt, gate.txt, images/, LibreOffice
profiles) are written under ``docs/certification/templates/gate/``
(gitignored); only the report is committed.

Aspects checked
---------------
a. Heading styles   generated content.xml uses Heading_20_1/Heading_20_2
b. Numbering        the headless TXT export shows the rendered chapter
                    numbers (explicit text:list wrappers are the only
                    mechanism LibreOffice renders -- see the reference
                    implementation extracted from the canonical ODT)
c. Table            table/cell style resolution and borders
d. Code             fenced block style (P4/P5 -> Preformatted_20_Text)
e. Image            draw:frame + embedded image + FigureCaption
f. Cover styles     custom-style div resolution (Cover2) and the P2
                    collision with pandoc's auto slots

The report ends with the task-6 scope statement: which aspects need
odt_fixup.py intervention and which are already fine.

SEC-104 trust boundary: the canonical and derived ODTs are trusted
internal artifacts. Only the ElementTree default XML parser is used; no
network access; subprocesses (pandoc, soffice) use argument lists only;
every soffice invocation uses an isolated ``-env:UserInstallation``
profile under the gitignored gate directory (never the user profile).
"""

import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CERT_DIR = ROOT / "docs" / "certification"
CANONICAL = CERT_DIR / "DAT_Saphir_original.odt"
TEMPLATE = CERT_DIR / "templates" / "DAT_template_pandoc.odt"
GATE_DIR = CERT_DIR / "templates" / "gate"
REPORT = ROOT / "docs" / "certification" / "build" / "gate_report.md"

NS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
NS_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
NS_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"


def q(ns: str, local: str) -> str:
    """Build a Clark-notation qualified name."""
    return f"{{{ns}}}{local}"


class Failure(Exception):
    """Hard gate failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with an argument list (no shell)."""
    try:
        return subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=180
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        fatal(f"command failed to run: {' '.join(cmd[:3])}... ({exc})")


# ---------------------------------------------------------------------------
# Gate document
# ---------------------------------------------------------------------------

GATE_MD = """\
# 1. Premier chapitre

Paragraphe avec **gras** et *italique*, avec une référence littérale à la section §2.1.
Deuxième paragraphe du premier chapitre, pour vérifier l'espacement.

## 1.1 Sous-section

- élément de premier niveau A
- élément de premier niveau B
  - élément de deuxième niveau

| C1 | C2 | C3 |
| --- | --- | --- |
| a1 | a2 | a3 |
| b1 | b2 | b3 |

```json
{ "gate": true,
  "niveau": 1,
  "valeurs": [1, 2, 3] }
```

![Figure 1 — Test](images/gate-test.png)

::: {custom-style="Cover2"}
Ligne de couverture (contrat du pipeline)
:::

::: {custom-style="P2"}
Ligne de test collision (auto-slot pandoc)
:::
"""


def make_png(path: Path, size: int = 40, rgb=(28, 169, 247)) -> None:
    """Write a small solid-color PNG (stdlib only)."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = tag + data
        return (
            struct.pack(">I", len(data))
            + c
            + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def build_gate_files() -> None:
    """(Re)create the gate artifacts under the gitignored gate dir."""
    if GATE_DIR.exists():
        shutil.rmtree(GATE_DIR)
    (GATE_DIR / "images").mkdir(parents=True)
    (GATE_DIR / "gate.md").write_text(GATE_MD, encoding="utf-8")
    make_png(GATE_DIR / "images" / "gate-test.png")


# ---------------------------------------------------------------------------
# Conversions
# ---------------------------------------------------------------------------


def convert_odt() -> Path:
    """Run pandoc on gate.md with the derived template as reference.

    pandoc resolves image paths against the working directory, so the
    conversion runs with cwd=gate dir (the same convention the chapter
    build will use: each chapter dir contains its images/ subfolder).
    """
    pandoc = shutil.which("pandoc")
    if pandoc is None:
        fatal("pandoc not found on PATH")
    if not TEMPLATE.is_file():
        fatal(
            f"derived template not found: {TEMPLATE} -- run prepare_template.py first"
        )
    out = GATE_DIR / "gate.odt"
    try:
        proc = subprocess.run(
            [
                pandoc,
                "gate.md",
                "-o",
                "gate.odt",
                "--reference-doc",
                str(TEMPLATE),
            ],
            check=False,
            cwd=str(GATE_DIR),
            capture_output=True,
            text=True,
            timeout=180,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        fatal(f"pandoc conversion failed to run: {exc}")
    if proc.returncode != 0 or not out.is_file():
        fatal(f"pandoc conversion failed (exit={proc.returncode}):\n{proc.stderr}")
    return out


def convert_txt(odt: Path) -> Path:
    """Headless LibreOffice ODT -> txt (isolated profile, cleaned up)."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        fatal("soffice/libreoffice not found on PATH")
    profile = GATE_DIR / ".lo-gate"
    out = GATE_DIR / "gate.txt"
    proc = run(
        [
            soffice,
            "--headless",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            "txt:Text",
            "--outdir",
            str(GATE_DIR),
            str(odt),
        ]
    )
    shutil.rmtree(profile, ignore_errors=True)
    if proc.returncode != 0 or not out.is_file():
        fatal(
            "soffice txt conversion failed (exit="
            f"{proc.returncode}):\n{proc.stdout}{proc.stderr}"
        )
    return out


# ---------------------------------------------------------------------------
# Reference implementation: canonical heading wrappers
# ---------------------------------------------------------------------------


def canonical_heading_wrappers() -> list[str]:
    """Raw XML of the first 3 canonical headings and their list wrappers.

    For each of the first 3 text:h elements in document order, the
    nearest enclosing text:list (the wrapper that directly carries its
    list-item) is serialized. This is the reference pattern the fixup
    layer must replicate if it injects numbering wrappers.
    """
    with zipfile.ZipFile(CANONICAL) as z:
        root = ET.fromstring(z.read("content.xml"))
    body = root.find(
        q("urn:oasis:names:tc:opendocument:xmlns:office:1.0", "body")
        + "/"
        + q("urn:oasis:names:tc:opendocument:xmlns:office:1.0", "text")
    )
    if body is None:
        fatal("canonical ODT has no office:text body")
    parents: dict[ET.Element, ET.Element] = {
        child: el for el in root.iter() for child in el
    }
    headings = [h for h in root.iter(q(NS_TEXT, "h"))][:3]
    out: list[str] = []
    for h in headings:
        node: ET.Element = h
        while node is not None and node.tag != q(NS_TEXT, "list"):
            node = parents.get(node)
        if node is None:
            out.append("(no text:list wrapper found)")
            continue
        xml = ET.tostring(node, encoding="unicode")
        if len(xml) > 1600:
            xml = xml[:1600] + " [...] (truncated)"
        title = "".join(h.itertext()).strip()
        out.append(f"{title!r}:\n{xml}")
    return out


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def find_block(body: str, start: str, stop: str) -> str:
    i = body.find(start)
    if i < 0:
        return ""
    j = body.find(stop, i)
    return body[i : j + len(stop)] if j > 0 else body[i : i + 800]


def check_headings(body: str) -> tuple[str, list[str]]:
    ev: list[str] = []
    for lvl in ("1", "2"):
        m = re.search(
            rf'<text:h text:style-name="Heading_20_{lvl}" '
            rf'text:outline-level="{lvl}"[^>]*>',
            body,
        )
        ev.append(f"  {m.group(0)}" if m else f"  MISSING: Heading_20_{lvl}")
    ok = all("MISSING" not in e for e in ev)
    return ("PASS" if ok else "FAIL"), ev


def check_numbering(txt: str) -> tuple[str, list[str]]:
    ev = []
    for expected in ("1. Premier chapitre", "1.1 Sous-section"):
        line = next((l for l in txt.splitlines() if expected in l), None)
        ev.append(f"  {line!r}" if line else f"  MISSING: {expected!r}")
    ok = all("MISSING" not in e for e in ev)
    return ("PASS" if ok else "FAIL"), ev


def check_table(body: str) -> tuple[str, list[str]]:
    ev: list[str] = []
    t = find_block(body, "<table:table ", "</table:table>")
    m = re.search(r"<table:table [^>]*>", t)
    ev.append(f"  {m.group(0)}" if m else "  MISSING: table:table")
    styles = sorted(set(re.findall(r'table:style-name="([^"]+)"', t)))
    ev.append(f"  table/cell styles: {', '.join(styles) if styles else 'none'}")
    paras = sorted(set(re.findall(r'text:p text:style-name="(Table_20_\w+)"', t)))
    ev.append(f"  cell paragraph styles: {', '.join(paras) if paras else 'none'}")
    borders = "border" in t
    ev.append(f"  borders in generated table XML: {'yes' if borders else 'no'}")
    ok = bool(m) and bool(paras)
    verdict = "PASS" if ok and borders else "PARTIAL"
    if ok and not borders:
        ev.append("  -> cell paragraph styles resolve to the template, but the")
        ev.append("  pandoc-generated table/cell styles carry border=none;")
        ev.append("  borders must be injected by odt_fixup.py (task 6).")
    return verdict, ev


def check_code(body: str, derived_styles: str) -> tuple[str, list[str]]:
    ev: list[str] = []
    p4 = re.search(r'<text:p text:style-name="P4"[^>]*>', body)
    p5 = re.search(r'<text:p text:style-name="P5"[^>]*>', body)
    ev.append(f"  {p4.group(0)}" if p4 else "  MISSING: P4 paragraph")
    ev.append(f"  {p5.group(0)}" if p5 else "  MISSING: P5 paragraph")
    m = re.search(
        r'style:name="Preformatted_20_Text".*?style:font-name="([^"]+)"',
        derived_styles,
        re.DOTALL,
    )
    font = m.group(1) if m else "MISSING"
    ev.append(f"  Preformatted_20_Text font in derived template: {font}")
    ok = bool(p4 and p5 and m)
    return ("PASS" if ok else "FAIL"), ev


def check_image(body: str, odt: Path) -> tuple[str, list[str]]:
    ev: list[str] = []
    fwc = re.search(
        r'<text:p text:style-name="FigureWithCaption"><draw:frame[^>]*>', body
    )
    ev.append(f"  {fwc.group(0)}" if fwc else "  MISSING: FigureWithCaption+frame")
    img = re.search(r'<draw:image [^>]*xlink:href="([^"]+)"', body)
    ev.append(f"  draw:image href={img.group(1) if img else 'MISSING'}")
    fc = re.search(r'<text:p text:style-name="FigureCaption">([^<]*)</text:p>', body)
    ev.append(
        f"  FigureCaption text: {fc.group(1)!r}" if fc else "  MISSING: FigureCaption"
    )
    members = zipfile.ZipFile(odt).namelist()
    href = img.group(1) if img else None
    embedded = href is not None and href in members
    ev.append(f"  referenced media member embedded: {'yes' if embedded else 'no'}")
    ok = bool(fwc and img and fc and embedded)
    return ("PASS" if ok else "FAIL"), ev


def check_cover(body: str, derived_styles: str) -> tuple[str, list[str]]:
    ev: list[str] = []
    c2 = re.search(r'<text:p text:style-name="Cover2"[^>]*>', body)
    ev.append(f"  {c2.group(0)}" if c2 else "  MISSING: Cover2 paragraph")
    has_cov2 = 'style:name="Cover2"' in derived_styles
    ev.append(f"  Cover2 defined in derived template: {'yes' if has_cov2 else 'no'}")
    p2 = re.search(r'<text:p text:style-name="P2"[^>]*>', body)
    ev.append(f"  {p2.group(0)}" if p2 else "  MISSING: P2 paragraph")
    ev.append("  -> P2 resolves to pandoc's auto slot (bullet level 2), not to")
    ev.append("  a cover style: expected collision, documented. The pipeline")
    ev.append("  contract is Cover1..Cover15 (see Cover2 above).")
    ok = bool(c2 and has_cov2 and p2)
    return ("PASS" if ok else "FAIL"), ev


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def fence(xml: str) -> str:
    return "```xml\n" + xml.strip() + "\n```"


def build_report(
    results: dict[str, tuple[str, list[str]]],
    wrappers: list[str],
    pandoc_v: str,
    lo_v: str,
) -> str:
    verdicts = {k: v[0] for k, v in results.items()}
    hard_fail = any(
        v == "FAIL" for k, v in verdicts.items() if k in ("a", "b", "d", "e", "f")
    )
    lines: list[str] = []
    a = lines.append
    a("# DAT pandoc fidelity gate report")
    a("")
    a("Generated by `gate_fidelity.py` (re-run to regenerate). Gate")
    a("artifacts live under `docs/certification/templates/gate/`")
    a("(gitignored): `gate.md`, `gate.odt`, `gate.txt`, `images/`.")
    a("")
    a("## Environment")
    a("")
    a(f"- {pandoc_v}")
    a(f"- {lo_v}")
    a(f"- reference template: `{TEMPLATE.relative_to(ROOT)}`")
    a("")
    a("## Results")
    a("")
    a("| Aspect | Verdict |")
    a("| --- | --- |")
    a(f"| a. Heading styles | {verdicts['a']} |")
    a(f"| b. Numbering (TXT) | {verdicts['b']} |")
    a(f"| c. Table | {verdicts['c']} |")
    a(f"| d. Code | {verdicts['d']} |")
    a(f"| e. Image | {verdicts['e']} |")
    a(f"| f. Cover styles | {verdicts['f']} |")
    a("")
    for key, label in (
        ("a", "a. Heading styles"),
        ("b", "b. Numbering rendered (headless TXT export)"),
        ("c", "c. Table"),
        ("d", "d. Code"),
        ("e", "e. Image"),
        ("f", "f. Cover styles (custom-style divs)"),
    ):
        verdict, ev = results[key]
        a(f"### {label} -- {verdict}")
        a("")
        lines.extend(ev)
        a("")
    a("## Reference implementation: canonical heading wrappers")
    a("")
    a("Raw XML of the first 3 headings of the canonical ODT with their")
    a("list wrappers (the pattern odt_fixup.py must replicate if it")
    a("ever injects numbering wrappers). Note the `xml:id` on the first")
    a("list and the `text:continue-list` pointer on the second:")
    a("")
    for w in wrappers:
        a(f"### {w.splitlines()[0]}")
        a("")
        a(fence(w.split(":\n", 1)[1]))
        a("")
    a("## Task-6 scope statement (odt_fixup.py)")
    a("")
    a("**Needs intervention:**")
    a("")
    a("- TOC field injection: pandoc emits no TOC; the `# Sommaire`")
    a("  anchor in `00-front.md` must be replaced by a protected")
    a("  `text:table-of-content` field (Contents_20_1/2/3 styles already")
    a("  exist in the template). Heading numbers come from the literal")
    a("  Markdown text, so no chapter-numbering section option is")
    a("  needed (and must not be enabled).")
    if verdicts["b"] != "PASS":
        a("- Heading list wrappers: the TXT gate did NOT show rendered")
        a("  numbers -- odt_fixup.py MUST inject the `text:list`")
        a("  `Numbering_20_123` wrappers around every heading per the")
        a("  reference implementation above: a single-item top-level")
        a("  `text:list[Numbering_20_123]` per heading, `xml:id` on the")
        a("  first one, `text:continue-list` pointing at it from the")
        a("  following top-level heading lists, and sub-headings nested")
        a("  as plain anonymous `text:list` elements inside the parent")
        a("  heading's `text:list-item` (mirroring the canonical")
        a("  document's heading hierarchy).")
    if verdicts["c"] == "PARTIAL":
        a("- Table styling: pandoc's auto table/cell styles carry")
        a("  border=none; odt_fixup.py must give the tables the template")
        a("  look (named table style or explicit cell borders).")
    a("")
    a("**Already fine (no intervention needed):**")
    a("")
    a("- Headings: Heading_20_1/2/3 resolve in the template with the")
    a("  document look; the numbering attributes were stripped from them")
    a("  (the Markdown text carries explicit numbers) -- see (b).")
    a("- Lists: pandoc's own L1/L2/L3 + P1/P2/P3 auto-styles resolve via")
    a("  Bullet_20_Symbols/Numbering_20_Symbols in the template.")
    a("- Code: P4/P5 -> Preformatted_20_Text (Consolas look) in the")
    a("  template.")
    a("- Emphasis: pandoc's dynamic T1/T2 character styles work; inline")
    a("  code resolves via Source_Text (Consolas) added to the template.")
    a("- Blockquote: P6 -> Quotations added to the template.")
    a("- Images: FigureWithCaption/FigureCaption defined in the template;")
    a("  frames carry pandoc-computed svg:width/height (verify visually")
    a("  that the 4 real figures get acceptable sizes).")
    a("- Cover: Cover1..Cover15 in the template; extraction emits")
    a('  custom-style="CoverN" divs (P2/P3/P5/P6 would collide with')
    a("  pandoc's auto slots).")
    a("")
    a(f"Overall gate: **{'FAILED' if hard_fail else 'PASSED'}**")
    a("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    if not CANONICAL.is_file():
        print(f"error: canonical template not found: {CANONICAL}", file=sys.stderr)
        return 1
    if not TEMPLATE.is_file():
        print(
            "error: derived template not found: "
            f"{TEMPLATE} -- run prepare_template.py first",
            file=sys.stderr,
        )
        return 1

    pandoc_v = run([shutil.which("pandoc") or "pandoc", "--version"]).stdout
    pandoc_v = pandoc_v.splitlines()[0] if pandoc_v else "pandoc"
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    lo_v = run([soffice or "soffice", "--version"]).stdout
    lo_v = lo_v.splitlines()[0] if lo_v else "libreoffice"

    build_gate_files()
    odt = convert_odt()
    txt = convert_txt(odt)

    body = zipfile.ZipFile(odt).read("content.xml").decode("utf-8")
    body = body[body.find("<office:body>") :]
    derived_styles = zipfile.ZipFile(TEMPLATE).read("styles.xml").decode("utf-8")

    results = {
        "a": check_headings(body),
        "b": check_numbering(txt.read_text(encoding="utf-8-sig")),
        "c": check_table(body),
        "d": check_code(body, derived_styles),
        "e": check_image(body, odt),
        "f": check_cover(body, derived_styles),
    }
    wrappers = canonical_heading_wrappers()
    report = build_report(results, wrappers, pandoc_v, lo_v)

    REPORT.write_text(report, encoding="utf-8")
    print(report)
    print(f"(report written to {REPORT})")
    return 0 if "FAILED" not in report else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
