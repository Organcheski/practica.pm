"""Сборка документов для сдачи в ``practice/``.

    python tools/docgen/build.py [report] [slides] [forms]

Без аргументов собирается всё. Нужны python-docx, python-pptx и pymupdf, а для
PDF и номеров страниц в оглавлении — конвертер: LibreOffice (``soffice``) или
команда из переменной ``DOCX_TO_PDF`` с подстановками ``{input}``,
``{output}`` и ``{outdir}``.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRACTICE = ROOT / "practice"
SOFFICE = "soffice --headless --convert-to pdf --outdir {outdir} {input}"


def to_pdf(source: Path) -> Path | None:
    command = os.environ.get("DOCX_TO_PDF") or (SOFFICE if shutil.which("soffice") else None)
    if not command:
        print("Нет конвертера в PDF: задайте DOCX_TO_PDF или установите LibreOffice")
        return None
    target = source.with_suffix(".pdf")
    values = {"input": str(source), "output": str(target), "outdir": str(source.parent)}
    subprocess.run([part.format(**values) for part in shlex.split(command)], check=True,
                   stdout=subprocess.DEVNULL)
    return target


def _normalize(text: str) -> str:
    return " ".join(text.split())


def heading_pages(pdf: Path, headings: list[str]) -> dict[str, int]:
    """Номера страниц заголовков в готовом PDF."""
    import pymupdf

    document = pymupdf.open(pdf)
    texts = [_normalize(page.get_text()) for page in document]

    def top(page) -> str:
        blocks = sorted(page.get_text("blocks"), key=lambda b: (b[1], b[0]))
        return _normalize(blocks[0][4]) if blocks else ""

    current = next(i for i, page in enumerate(document) if top(page) == headings[0])
    pages = {}
    for heading in headings:
        current = next(i for i in range(current, len(texts))
                       if _normalize(heading) in texts[i])
        pages[heading] = current + 1
    return pages


def build_report() -> None:
    import report

    path = PRACTICE / "report.docx"
    headings = report.build(path)
    pdf = to_pdf(path)
    if not pdf:
        return
    pages = heading_pages(pdf, headings)
    for _ in range(2):
        report.build(path, pages)
        pdf = to_pdf(path)
        actual = heading_pages(pdf, headings)
        if actual == pages:
            break
        pages = actual
    else:
        raise SystemExit("Номера страниц в оглавлении не сошлись")
    import pymupdf

    total = len(pymupdf.open(pdf))
    first = pages["ВВЕДЕНИЕ"]
    appendix = min(page for title, page in pages.items() if title.startswith("ПРИЛОЖЕНИЕ"))
    print(f"report: {total} стр., основная часть {appendix - first} стр. "
          f"(с {first} по {appendix - 1})")


def main(targets: list[str]) -> None:
    PRACTICE.mkdir(exist_ok=True)
    targets = targets or ["report", "slides", "forms"]
    if "report" in targets:
        build_report()
    if "slides" in targets:
        import slides

        slides.build(PRACTICE / "presentation.pptx")
        to_pdf(PRACTICE / "presentation.pptx")
    if "forms" in targets:
        import forms

        for path in forms.build(PRACTICE):
            to_pdf(path)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    main(sys.argv[1:])
